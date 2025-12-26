"""Prometheus metrics exporter for database monitoring."""
import logging
from typing import Dict, Any
from prometheus_client import Counter, Gauge, Histogram, CollectorRegistry, generate_latest

from .connectors import DatabaseConnector

logger = logging.getLogger(__name__)


class MetricsExporter:
    """Exports database metrics in Prometheus format."""
    
    def __init__(self, database_name: str):
        """Initialize metrics exporter.
        
        Args:
            database_name: Name of the database being monitored
        """
        self.database_name = database_name
        self.registry = CollectorRegistry()
        
        # Initialize metrics
        self._init_metrics()
    
    def _init_metrics(self) -> None:
        """Initialize Prometheus metrics."""
        # Query metrics
        self.slow_queries_total = Counter(
            'db_slow_queries_total',
            'Total number of slow queries detected',
            ['database', 'severity'],
            registry=self.registry
        )
        
        self.query_duration_histogram = Histogram(
            'db_query_duration_seconds',
            'Query execution time distribution',
            ['database'],
            buckets=[0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0],
            registry=self.registry
        )
        
        # Connection pool metrics
        self.connection_pool_usage = Gauge(
            'db_connection_pool_usage_percent',
            'Connection pool utilization percentage',
            ['database'],
            registry=self.registry
        )
        
        self.active_connections = Gauge(
            'db_active_connections',
            'Number of active database connections',
            ['database'],
            registry=self.registry
        )
        
        self.idle_connections = Gauge(
            'db_idle_connections',
            'Number of idle database connections',
            ['database'],
            registry=self.registry
        )
        
        self.max_connections = Gauge(
            'db_max_connections',
            'Maximum allowed database connections',
            ['database'],
            registry=self.registry
        )
        
        # Replication metrics
        self.replication_lag_seconds = Gauge(
            'db_replication_lag_seconds',
            'Replication lag in seconds',
            ['database', 'replica'],
            registry=self.registry
        )
        
        self.replication_lag_bytes = Gauge(
            'db_replication_lag_bytes',
            'Replication lag in bytes',
            ['database', 'replica'],
            registry=self.registry
        )
        
        # Query killer metrics
        self.queries_killed_total = Counter(
            'db_queries_killed_total',
            'Total number of queries killed',
            ['database', 'reason'],
            registry=self.registry
        )
        
        # Index recommendations
        self.index_recommendations_total = Gauge(
            'db_index_recommendations_total',
            'Number of active index recommendations',
            ['database'],
            registry=self.registry
        )
        
        self.unused_indexes_total = Gauge(
            'db_unused_indexes_total',
            'Number of unused indexes detected',
            ['database'],
            registry=self.registry
        )
        
        # Health status
        self.health_status = Gauge(
            'db_health_status',
            'Database health status (1=healthy, 0=unhealthy)',
            ['database'],
            registry=self.registry
        )
        
        self.issues_count = Gauge(
            'db_issues_count',
            'Number of detected database issues',
            ['database'],
            registry=self.registry
        )
    
    def update_query_metrics(self, slow_count: int, very_slow_count: int) -> None:
        """Update query-related metrics.
        
        Args:
            slow_count: Number of slow queries
            very_slow_count: Number of very slow queries
        """
        if slow_count > 0:
            self.slow_queries_total.labels(
                database=self.database_name,
                severity='slow'
            ).inc(slow_count)
        
        if very_slow_count > 0:
            self.slow_queries_total.labels(
                database=self.database_name,
                severity='very_slow'
            ).inc(very_slow_count)
    
    def record_query_duration(self, duration_seconds: float) -> None:
        """Record a query duration.
        
        Args:
            duration_seconds: Query duration in seconds
        """
        self.query_duration_histogram.labels(
            database=self.database_name
        ).observe(duration_seconds)
    
    def update_connection_pool_metrics(self, stats: Dict[str, Any]) -> None:
        """Update connection pool metrics.
        
        Args:
            stats: Connection pool statistics
        """
        self.connection_pool_usage.labels(
            database=self.database_name
        ).set(stats.get('utilization_percentage', 0))
        
        self.active_connections.labels(
            database=self.database_name
        ).set(stats.get('active_connections', 0))
        
        self.idle_connections.labels(
            database=self.database_name
        ).set(stats.get('idle_connections', 0))
        
        self.max_connections.labels(
            database=self.database_name
        ).set(stats.get('max_connections', 0))
    
    def update_replication_metrics(self, replica_name: str, lag_seconds: float, lag_bytes: int = None) -> None:
        """Update replication metrics.
        
        Args:
            replica_name: Name of the replica
            lag_seconds: Replication lag in seconds
            lag_bytes: Replication lag in bytes (optional)
        """
        self.replication_lag_seconds.labels(
            database=self.database_name,
            replica=replica_name
        ).set(lag_seconds)
        
        if lag_bytes is not None:
            self.replication_lag_bytes.labels(
                database=self.database_name,
                replica=replica_name
            ).set(lag_bytes)
    
    def record_query_killed(self, reason: str) -> None:
        """Record a killed query.
        
        Args:
            reason: Reason for killing the query
        """
        self.queries_killed_total.labels(
            database=self.database_name,
            reason=reason
        ).inc()
    
    def update_index_metrics(self, recommendations_count: int, unused_count: int) -> None:
        """Update index-related metrics.
        
        Args:
            recommendations_count: Number of index recommendations
            unused_count: Number of unused indexes
        """
        self.index_recommendations_total.labels(
            database=self.database_name
        ).set(recommendations_count)
        
        self.unused_indexes_total.labels(
            database=self.database_name
        ).set(unused_count)
    
    def update_health_metrics(self, is_healthy: bool, issues_count: int) -> None:
        """Update health status metrics.
        
        Args:
            is_healthy: Whether the database is healthy
            issues_count: Number of detected issues
        """
        self.health_status.labels(
            database=self.database_name
        ).set(1 if is_healthy else 0)
        
        self.issues_count.labels(
            database=self.database_name
        ).set(issues_count)
    
    def generate_metrics(self) -> bytes:
        """Generate Prometheus metrics in text format.
        
        Returns:
            Metrics in Prometheus text format
        """
        return generate_latest(self.registry)
