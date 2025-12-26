"""MySQL database connector implementation."""
import pymysql
import pymysql.cursors
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
import logging

from .base import (
    DatabaseConnector, QueryInfo, ConnectionPoolStats,
    ReplicationStats, IndexRecommendation
)

logger = logging.getLogger(__name__)


class MySQLConnector(DatabaseConnector):
    """MySQL-specific database connector."""
    
    def connect(self) -> None:
        """Establish MySQL connection."""
        try:
            self._connection = pymysql.connect(
                host=self.host,
                port=self.port,
                user=self.user,
                password=self.password,
                database=self.database,
                cursorclass=pymysql.cursors.DictCursor,
                autocommit=False
            )
            
            # Enable performance schema if not already enabled
            with self._connection.cursor() as cursor:
                cursor.execute("SELECT @@performance_schema;")
                result = cursor.fetchone()
                if not result or not result['@@performance_schema']:
                    logger.warning("Performance Schema is not enabled. Some monitoring features will be limited.")
            
            logger.info(f"Connected to MySQL database: {self.name}")
        except pymysql.Error as e:
            logger.error(f"Failed to connect to MySQL: {e}")
            raise
    
    def disconnect(self) -> None:
        """Close MySQL connection."""
        if self._connection:
            self._connection.close()
            logger.info(f"Disconnected from MySQL database: {self.name}")
    
    def execute_query(self, query: str) -> List[Dict[str, Any]]:
        """Execute a query and return results."""
        try:
            with self._connection.cursor() as cursor:
                cursor.execute(query)
                if cursor.description:  # SELECT query
                    return cursor.fetchall()
                else:  # Non-SELECT query
                    self._connection.commit()
                    return []
        except pymysql.Error as e:
            self._connection.rollback()
            logger.error(f"Query execution failed: {e}")
            raise
    
    def get_slow_queries(self, threshold_ms: int = 1000, limit: int = 100) -> List[QueryInfo]:
        """Get slow queries from performance_schema."""
        threshold_sec = threshold_ms / 1000.0
        query = f"""
        SELECT 
            DIGEST_TEXT as query_text,
            DIGEST as query_id,
            AVG_TIMER_WAIT / 1000000000 as avg_duration_sec,
            MAX_TIMER_WAIT / 1000000000 as max_duration_sec,
            COUNT_STAR as execution_count,
            SUM_ROWS_EXAMINED as rows_examined,
            SUM_ROWS_SENT as rows_sent
        FROM performance_schema.events_statements_summary_by_digest
        WHERE AVG_TIMER_WAIT / 1000000000 > {threshold_sec}
            AND DIGEST_TEXT IS NOT NULL
            AND DIGEST_TEXT NOT LIKE '%performance_schema%'
        ORDER BY AVG_TIMER_WAIT DESC
        LIMIT {limit};
        """
        
        try:
            results = self.execute_query(query)
            queries = []
            for row in results:
                queries.append(QueryInfo(
                    query_id=str(row['query_id']),
                    query_text=row['query_text'],
                    duration_ms=float(row['avg_duration_sec']) * 1000,
                    start_time=datetime.now(),  # Approximate
                    database=self.database,
                    user='unknown',
                    state='completed',
                    rows_examined=row.get('rows_examined'),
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
            ID as query_id,
            USER as user,
            DB as database,
            COMMAND as state,
            TIME as duration_sec,
            INFO as query_text
        FROM information_schema.PROCESSLIST
        WHERE COMMAND != 'Sleep'
            AND ID != CONNECTION_ID()
            AND INFO IS NOT NULL
        ORDER BY TIME DESC;
        """
        
        try:
            results = self.execute_query(query)
            queries = []
            for row in results:
                queries.append(QueryInfo(
                    query_id=str(row['query_id']),
                    query_text=row['query_text'] or '',
                    duration_ms=float(row['duration_sec']) * 1000 if row['duration_sec'] else 0.0,
                    start_time=datetime.now() - timedelta(seconds=row['duration_sec'] or 0),
                    database=row['database'] or '',
                    user=row['user'],
                    state=row['state']
                ))
            return queries
        except Exception as e:
            logger.error(f"Failed to get running queries: {e}")
            return []
    
    def kill_query(self, query_id: str, dry_run: bool = False) -> bool:
        """Kill a running query by connection ID."""
        if dry_run:
            logger.info(f"[DRY RUN] Would kill query with ID: {query_id}")
            return True
        
        try:
            query = f"KILL {query_id};"
            self.execute_query(query)
            logger.info(f"Killed query with ID: {query_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to kill query {query_id}: {e}")
            return False
    
    def get_connection_pool_stats(self) -> ConnectionPoolStats:
        """Get MySQL connection statistics."""
        queries = {
            'threads': "SHOW STATUS LIKE 'Threads_%';",
            'max_conn': "SHOW VARIABLES LIKE 'max_connections';"
        }
        
        try:
            # Get thread stats
            thread_results = self.execute_query(queries['threads'])
            thread_stats = {row['Variable_name']: int(row['Value']) for row in thread_results}
            
            # Get max connections
            max_conn_results = self.execute_query(queries['max_conn'])
            max_connections = int(max_conn_results[0]['Value']) if max_conn_results else 151
            
            threads_connected = thread_stats.get('Threads_connected', 0)
            threads_running = thread_stats.get('Threads_running', 0)
            
            return ConnectionPoolStats(
                total_connections=threads_connected,
                active_connections=threads_running,
                idle_connections=threads_connected - threads_running,
                waiting_connections=0,  # MySQL doesn't expose this directly
                max_connections=max_connections
            )
        except Exception as e:
            logger.error(f"Failed to get connection pool stats: {e}")
            return ConnectionPoolStats(0, 0, 0, 0, 151)
    
    def get_replication_stats(self) -> List[ReplicationStats]:
        """Get MySQL replication lag information."""
        query = "SHOW SLAVE STATUS;"
        
        try:
            results = self.execute_query(query)
            
            if not results:
                # Not a replica or no replication configured
                return []
            
            stats = []
            for row in results:
                slave_io_running = row.get('Slave_IO_Running', 'No')
                slave_sql_running = row.get('Slave_SQL_Running', 'No')
                is_replicating = (slave_io_running == 'Yes' and slave_sql_running == 'Yes')
                
                seconds_behind = row.get('Seconds_Behind_Master')
                lag_seconds = float(seconds_behind) if seconds_behind is not None else 0.0
                
                last_error = row.get('Last_Error') or row.get('Last_IO_Error') or row.get('Last_SQL_Error')
                
                stats.append(ReplicationStats(
                    replica_name=row.get('Master_Host', 'master'),
                    lag_seconds=lag_seconds,
                    is_replicating=is_replicating,
                    last_error=last_error if last_error else None
                ))
            
            return stats
        except Exception as e:
            logger.error(f"Failed to get replication stats: {e}")
            return []
    
    def analyze_indexes(self, min_table_size_mb: int = 10) -> List[IndexRecommendation]:
        """Analyze tables and suggest index optimizations."""
        recommendations = []
        
        # Find tables with many full table scans
        query = f"""
        SELECT 
            object_schema,
            object_name,
            count_read,
            count_fetch,
            count_insert,
            count_update,
            count_delete
        FROM performance_schema.table_io_waits_summary_by_table
        WHERE object_schema NOT IN ('mysql', 'information_schema', 'performance_schema', 'sys')
            AND count_read > 1000
        ORDER BY count_read DESC
        LIMIT 20;
        """
        
        try:
            results = self.execute_query(query)
            
            for row in results:
                table_name = f"{row['object_schema']}.{row['object_name']}"
                
                # Get table size
                size_query = f"""
                SELECT 
                    ROUND(((data_length + index_length) / 1024 / 1024), 2) as size_mb
                FROM information_schema.TABLES
                WHERE table_schema = '{row['object_schema']}'
                    AND table_name = '{row['object_name']}';
                """
                size_result = self.execute_query(size_query)
                size_mb = float(size_result[0]['size_mb']) if size_result else 0
                
                if size_mb < min_table_size_mb:
                    continue
                
                # Simplified recommendation - in production, analyze actual query patterns
                recommendations.append(IndexRecommendation(
                    table_name=table_name,
                    columns=['id'],  # Placeholder
                    index_type='BTREE',
                    create_statement=f"CREATE INDEX idx_{row['object_name']}_recommended ON {table_name} (id);",
                    estimated_size_mb=size_mb * 0.1,
                    estimated_improvement_percentage=40.0,
                    reason=f"Table has {row['count_read']} read operations",
                    query_examples=[]
                ))
        except Exception as e:
            logger.error(f"Failed to analyze indexes: {e}")
        
        return recommendations
    
    def get_unused_indexes(self, min_days: int = 30) -> List[Dict[str, Any]]:
        """Find indexes that haven't been used recently."""
        query = """
        SELECT 
            object_schema,
            object_name,
            index_name,
            0 as index_scans
        FROM performance_schema.table_io_waits_summary_by_index_usage
        WHERE index_name IS NOT NULL
            AND index_name != 'PRIMARY'
            AND object_schema NOT IN ('mysql', 'information_schema', 'performance_schema', 'sys')
            AND count_star = 0
        ORDER BY object_schema, object_name;
        """
        
        try:
            results = self.execute_query(query)
            
            # Enhance with size information
            enhanced_results = []
            for row in results:
                size_query = f"""
                SELECT 
                    ROUND(index_length / 1024 / 1024, 2) as size_mb
                FROM information_schema.TABLES
                WHERE table_schema = '{row['object_schema']}'
                    AND table_name = '{row['object_name']}';
                """
                size_result = self.execute_query(size_query)
                
                enhanced_row = dict(row)
                enhanced_row['size_mb'] = float(size_result[0]['size_mb']) if size_result else 0
                enhanced_results.append(enhanced_row)
            
            return enhanced_results
        except Exception as e:
            logger.error(f"Failed to get unused indexes: {e}")
            return []
