"""Base database connector interface."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import List, Dict, Any, Optional
from enum import Enum


class DatabaseType(Enum):
    """Supported database types."""
    POSTGRESQL = "postgresql"
    MYSQL = "mysql"


@dataclass
class QueryInfo:
    """Information about a database query."""
    query_id: str
    query_text: str
    duration_ms: float
    start_time: datetime
    database: str
    user: str
    state: str
    wait_event: Optional[str] = None
    rows_examined: Optional[int] = None
    rows_sent: Optional[int] = None


@dataclass
class ConnectionPoolStats:
    """Connection pool statistics."""
    total_connections: int
    active_connections: int
    idle_connections: int
    waiting_connections: int
    max_connections: int
    
    @property
    def utilization_percentage(self) -> float:
        """Calculate pool utilization percentage."""
        if self.max_connections == 0:
            return 0.0
        return (self.total_connections / self.max_connections) * 100


@dataclass
class ReplicationStats:
    """Replication lag statistics."""
    replica_name: str
    lag_seconds: float
    lag_bytes: Optional[int] = None
    is_replicating: bool = True
    last_error: Optional[str] = None


@dataclass
class IndexRecommendation:
    """Index optimization recommendation."""
    table_name: str
    columns: List[str]
    index_type: str  # btree, hash, gin, etc.
    create_statement: str
    estimated_size_mb: float
    estimated_improvement_percentage: float
    reason: str
    query_examples: List[str]


@dataclass
class DatabaseHealth:
    """Overall database health status."""
    database_name: str
    timestamp: datetime
    slow_query_count: int
    very_slow_query_count: int
    connection_pool_stats: ConnectionPoolStats
    replication_stats: List[ReplicationStats]
    is_healthy: bool
    issues: List[str]


class DatabaseConnector(ABC):
    """Abstract base class for database connectors."""
    
    def __init__(self, config: Dict[str, Any]):
        """Initialize database connector with configuration."""
        self.config = config
        self.name = config['name']
        self.host = config['host']
        self.port = config['port']
        self.database = config['database']
        self.user = config['user']
        self.password = config.get('password', '')
        self._connection = None
        self._pool = None
    
    @abstractmethod
    def connect(self) -> None:
        """Establish database connection."""
        pass
    
    @abstractmethod
    def disconnect(self) -> None:
        """Close database connection."""
        pass
    
    @abstractmethod
    def get_slow_queries(self, threshold_ms: int = 1000, limit: int = 100) -> List[QueryInfo]:
        """Get slow queries from the database.
        
        Args:
            threshold_ms: Minimum query duration in milliseconds
            limit: Maximum number of queries to return
            
        Returns:
            List of slow queries
        """
        pass
    
    @abstractmethod
    def get_running_queries(self) -> List[QueryInfo]:
        """Get all currently running queries.
        
        Returns:
            List of currently running queries
        """
        pass
    
    @abstractmethod
    def kill_query(self, query_id: str, dry_run: bool = False) -> bool:
        """Kill a running query.
        
        Args:
            query_id: ID of the query to kill
            dry_run: If True, only simulate the kill without executing
            
        Returns:
            True if successful, False otherwise
        """
        pass
    
    @abstractmethod
    def get_connection_pool_stats(self) -> ConnectionPoolStats:
        """Get connection pool statistics.
        
        Returns:
            Connection pool statistics
        """
        pass
    
    @abstractmethod
    def get_replication_stats(self) -> List[ReplicationStats]:
        """Get replication lag information.
        
        Returns:
            List of replication statistics for all replicas
        """
        pass
    
    @abstractmethod
    def analyze_indexes(self, min_table_size_mb: int = 10) -> List[IndexRecommendation]:
        """Analyze tables and suggest index optimizations.
        
        Args:
            min_table_size_mb: Minimum table size to analyze
            
        Returns:
            List of index recommendations
        """
        pass
    
    @abstractmethod
    def get_unused_indexes(self, min_days: int = 30) -> List[Dict[str, Any]]:
        """Find indexes that haven't been used recently.
        
        Args:
            min_days: Minimum days without usage to consider index unused
            
        Returns:
            List of unused indexes with their details
        """
        pass
    
    @abstractmethod
    def execute_query(self, query: str) -> List[Dict[str, Any]]:
        """Execute a query and return results.
        
        Args:
            query: SQL query to execute
            
        Returns:
            Query results as list of dictionaries
        """
        pass
    
    def get_health(self, slow_query_threshold_ms: int = 1000) -> DatabaseHealth:
        """Get overall database health status.
        
        Args:
            slow_query_threshold_ms: Threshold for slow queries
            
        Returns:
            Database health status
        """
        slow_queries = self.get_slow_queries(threshold_ms=slow_query_threshold_ms)
        very_slow_queries = [q for q in slow_queries if q.duration_ms >= 5000]
        connection_stats = self.get_connection_pool_stats()
        replication_stats = self.get_replication_stats()
        
        issues = []
        is_healthy = True
        
        # Check slow queries
        if len(slow_queries) > 10:
            issues.append(f"High number of slow queries: {len(slow_queries)}")
            is_healthy = False
        
        # Check connection pool
        if connection_stats.utilization_percentage > 90:
            issues.append(f"Connection pool near capacity: {connection_stats.utilization_percentage:.1f}%")
            is_healthy = False
        elif connection_stats.utilization_percentage > 70:
            issues.append(f"Connection pool usage high: {connection_stats.utilization_percentage:.1f}%")
        
        # Check replication lag
        for replica in replication_stats:
            if not replica.is_replicating:
                issues.append(f"Replica {replica.replica_name} is not replicating")
                is_healthy = False
            elif replica.lag_seconds > 30:
                issues.append(f"High replication lag on {replica.replica_name}: {replica.lag_seconds:.1f}s")
                is_healthy = False
            elif replica.lag_seconds > 5:
                issues.append(f"Replication lag on {replica.replica_name}: {replica.lag_seconds:.1f}s")
        
        return DatabaseHealth(
            database_name=self.name,
            timestamp=datetime.now(),
            slow_query_count=len(slow_queries),
            very_slow_query_count=len(very_slow_queries),
            connection_pool_stats=connection_stats,
            replication_stats=replication_stats,
            is_healthy=is_healthy,
            issues=issues
        )
