"""PostgreSQL database connector implementation."""
import psycopg2
import psycopg2.pool
import psycopg2.extras
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
import logging

from .base import (
    DatabaseConnector, QueryInfo, ConnectionPoolStats,
    ReplicationStats, IndexRecommendation
)

logger = logging.getLogger(__name__)


class PostgreSQLConnector(DatabaseConnector):
    """PostgreSQL-specific database connector."""
    
    def connect(self) -> None:
        """Establish PostgreSQL connection pool."""
        try:
            pool_size = self.config.get('pool_size', 5)
            max_overflow = self.config.get('max_overflow', 10)
            
            # Build connection params, excluding password if empty
            conn_params = {
                'host': self.host,
                'port': self.port,
                'database': self.database,
                'user': self.user,
                'cursor_factory': psycopg2.extras.RealDictCursor
            }
            
            # Only include password if it's not empty
            if self.password:
                conn_params['password'] = self.password
            
            self._pool = psycopg2.pool.SimpleConnectionPool(
                pool_size,
                pool_size + max_overflow,
                **conn_params
            )
            
            # Enable pg_stat_statements if available
            conn = self._pool.getconn()
            try:
                with conn.cursor() as cur:
                    cur.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements;")
                    conn.commit()
            except psycopg2.Error as e:
                logger.warning(f"Could not enable pg_stat_statements: {e}")
                conn.rollback()
            finally:
                self._pool.putconn(conn)
            
            logger.info(f"Connected to PostgreSQL database: {self.name}")
        except psycopg2.Error as e:
            logger.error(f"Failed to connect to PostgreSQL: {e}")
            raise
    
    def disconnect(self) -> None:
        """Close PostgreSQL connection pool."""
        if self._pool:
            self._pool.closeall()
            logger.info(f"Disconnected from PostgreSQL database: {self.name}")
    
    def execute_query(self, query: str) -> List[Dict[str, Any]]:
        """Execute a query and return results."""
        conn = self._pool.getconn()
        try:
            with conn.cursor() as cur:
                cur.execute(query)
                if cur.description:  # SELECT query
                    return [dict(row) for row in cur.fetchall()]
                else:  # Non-SELECT query
                    conn.commit()
                    return []
        except psycopg2.Error as e:
            conn.rollback()
            logger.error(f"Query execution failed: {e}")
            raise
        finally:
            self._pool.putconn(conn)
    
    def get_slow_queries(self, threshold_ms: int = 1000, limit: int = 100) -> List[QueryInfo]:
        """Get slow queries using pg_stat_statements."""
        query = f"""
        SELECT 
            queryid::text as query_id,
            query as query_text,
            mean_exec_time as duration_ms,
            calls,
            total_exec_time,
            rows as rows_sent
        FROM pg_stat_statements
        WHERE mean_exec_time > {threshold_ms}
        ORDER BY mean_exec_time DESC
        LIMIT {limit};
        """
        
        try:
            results = self.execute_query(query)
            queries = []
            for row in results:
                queries.append(QueryInfo(
                    query_id=str(row['query_id']),
                    query_text=row['query_text'],
                    duration_ms=float(row['duration_ms']),
                    start_time=datetime.now(),  # Approximate
                    database=self.database,
                    user='unknown',  # pg_stat_statements doesn't track this easily
                    state='completed',
                    rows_sent=row.get('rows_sent')
                ))
            return queries
        except Exception as e:
            logger.error(f"Failed to get slow queries: {e}")
            return []
    
    def get_running_queries(self) -> List[QueryInfo]:
        """Get all currently running queries."""
        query = """
        SELECT 
            pid::text as query_id,
            query as query_text,
            EXTRACT(EPOCH FROM (now() - query_start)) * 1000 as duration_ms,
            query_start as start_time,
            datname as database,
            usename as user,
            state,
            wait_event
        FROM pg_stat_activity
        WHERE state != 'idle'
            AND pid != pg_backend_pid()
            AND query NOT LIKE '%pg_stat_activity%'
        ORDER BY query_start;
        """
        
        try:
            results = self.execute_query(query)
            queries = []
            for row in results:
                queries.append(QueryInfo(
                    query_id=str(row['query_id']),
                    query_text=row['query_text'],
                    duration_ms=float(row['duration_ms']) if row['duration_ms'] else 0.0,
                    start_time=row['start_time'],
                    database=row['database'],
                    user=row['user'],
                    state=row['state'],
                    wait_event=row.get('wait_event')
                ))
            return queries
        except Exception as e:
            logger.error(f"Failed to get running queries: {e}")
            return []
    
    def kill_query(self, query_id: str, dry_run: bool = False) -> bool:
        """Kill a running query by PID."""
        if dry_run:
            logger.info(f"[DRY RUN] Would kill query with PID: {query_id}")
            return True
        
        try:
            query = f"SELECT pg_terminate_backend({query_id});"
            result = self.execute_query(query)
            logger.info(f"Killed query with PID: {query_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to kill query {query_id}: {e}")
            return False
    
    def get_connection_pool_stats(self) -> ConnectionPoolStats:
        """Get PostgreSQL connection statistics."""
        query = """
        SELECT 
            count(*) FILTER (WHERE state = 'active') as active,
            count(*) FILTER (WHERE state = 'idle') as idle,
            count(*) FILTER (WHERE wait_event IS NOT NULL) as waiting,
            count(*) as total
        FROM pg_stat_activity;
        """
        
        try:
            results = self.execute_query(query)
            row = results[0] if results else {}
            
            # Get max connections
            max_conn_query = "SHOW max_connections;"
            max_results = self.execute_query(max_conn_query)
            max_connections = int(max_results[0]['max_connections']) if max_results else 100
            
            return ConnectionPoolStats(
                total_connections=row.get('total', 0),
                active_connections=row.get('active', 0),
                idle_connections=row.get('idle', 0),
                waiting_connections=row.get('waiting', 0),
                max_connections=max_connections
            )
        except Exception as e:
            logger.error(f"Failed to get connection pool stats: {e}")
            return ConnectionPoolStats(0, 0, 0, 0, 100)
    
    def get_replication_stats(self) -> List[ReplicationStats]:
        """Get PostgreSQL replication lag information."""
        # Check if this is a primary server
        is_primary_query = "SELECT pg_is_in_recovery();"
        
        try:
            result = self.execute_query(is_primary_query)
            is_replica = result[0]['pg_is_in_recovery'] if result else False
            
            if is_replica:
                # On replica, check lag from primary
                query = """
                SELECT 
                    EXTRACT(EPOCH FROM (now() - pg_last_xact_replay_timestamp())) as lag_seconds;
                """
            else:
                # On primary, check replication to replicas
                query = """
                SELECT 
                    client_addr::text as replica_name,
                    EXTRACT(EPOCH FROM (now() - backend_start)) as connection_age,
                    state,
                    COALESCE(
                        EXTRACT(EPOCH FROM (now() - reply_time)),
                        0
                    ) as lag_seconds,
                    pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn)::bigint as lag_bytes
                FROM pg_stat_replication;
                """
            
            results = self.execute_query(query)
            
            if is_replica:
                # Single replica stats
                if results:
                    lag = results[0].get('lag_seconds', 0)
                    return [ReplicationStats(
                        replica_name='this_replica',
                        lag_seconds=float(lag) if lag else 0.0,
                        is_replicating=True
                    )]
                return []
            else:
                # Multiple replica stats
                stats = []
                for row in results:
                    stats.append(ReplicationStats(
                        replica_name=row.get('replica_name', 'unknown'),
                        lag_seconds=float(row.get('lag_seconds', 0)),
                        lag_bytes=row.get('lag_bytes'),
                        is_replicating=row.get('state') == 'streaming',
                        last_error=None
                    ))
                return stats
        except Exception as e:
            logger.error(f"Failed to get replication stats: {e}")
            return []
    
    def analyze_indexes(self, min_table_size_mb: int = 10) -> List[IndexRecommendation]:
        """Analyze tables and suggest index optimizations."""
        recommendations = []
        
        # Find tables with sequential scans on large tables
        query = f"""
        SELECT 
            schemaname,
            tablename,
            seq_scan,
            seq_tup_read,
            idx_scan,
            pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) as size,
            pg_total_relation_size(schemaname||'.'||tablename) / (1024*1024) as size_mb
        FROM pg_stat_user_tables
        WHERE pg_total_relation_size(schemaname||'.'||tablename) > {min_table_size_mb * 1024 * 1024}
            AND seq_scan > 0
            AND (idx_scan = 0 OR seq_scan > idx_scan * 10)
        ORDER BY seq_tup_read DESC
        LIMIT 20;
        """
        
        try:
            results = self.execute_query(query)
            
            for row in results:
                table_name = f"{row['schemaname']}.{row['tablename']}"
                
                # This is a simplified recommendation
                # In production, you'd analyze query patterns from pg_stat_statements
                recommendations.append(IndexRecommendation(
                    table_name=table_name,
                    columns=['id'],  # Placeholder - would analyze actual queries
                    index_type='btree',
                    create_statement=f"CREATE INDEX CONCURRENTLY idx_{row['tablename']}_recommended ON {table_name} (id);",
                    estimated_size_mb=float(row['size_mb']) * 0.1,  # Rough estimate
                    estimated_improvement_percentage=50.0,  # Would calculate based on query analysis
                    reason=f"Table has {row['seq_scan']} sequential scans with {row['seq_tup_read']} rows read",
                    query_examples=[]
                ))
        except Exception as e:
            logger.error(f"Failed to analyze indexes: {e}")
        
        return recommendations
    
    def get_unused_indexes(self, min_days: int = 30) -> List[Dict[str, Any]]:
        """Find indexes that haven't been used recently."""
        query = """
        SELECT 
            schemaname,
            tablename,
            indexname,
            idx_scan,
            pg_size_pretty(pg_relation_size(indexrelid)) as index_size,
            pg_relation_size(indexrelid) / (1024*1024) as size_mb
        FROM pg_stat_user_indexes
        WHERE idx_scan = 0
            AND indexrelid::regclass::text NOT LIKE '%_pkey'
            AND pg_relation_size(indexrelid) > 1024*1024  -- Larger than 1MB
        ORDER BY pg_relation_size(indexrelid) DESC;
        """
        
        try:
            results = self.execute_query(query)
            return [dict(row) for row in results]
        except Exception as e:
            logger.error(f"Failed to get unused indexes: {e}")
            return []
