"""Main database monitor orchestrator."""
import logging
import yaml
import os
from typing import Dict, List, Any, Optional
from pathlib import Path
from dotenv import load_dotenv

from .connectors import create_connector, DatabaseConnector
from .query_monitor import QueryMonitor
from .query_killer import QueryKiller
from .metrics import MetricsExporter

logger = logging.getLogger(__name__)


class DatabaseMonitor:
    """Main database monitoring system."""
    
    def __init__(self, config_path: str = 'config.yaml'):
        """Initialize database monitor.
        
        Args:
            config_path: Path to configuration file
        """
        # Load environment variables
        load_dotenv()
        
        # Load configuration
        self.config = self._load_config(config_path)
        
        # Initialize components
        self.connectors: Dict[str, DatabaseConnector] = {}
        self.query_monitors: Dict[str, QueryMonitor] = {}
        self.query_killers: Dict[str, QueryKiller] = {}
        self.metrics_exporters: Dict[str, MetricsExporter] = {}
        
        # Setup databases
        self._setup_databases()
        
        logger.info(f"Initialized database monitor with {len(self.connectors)} databases")
    
    def _load_config(self, config_path: str) -> Dict[str, Any]:
        """Load configuration from YAML file.
        
        Args:
            config_path: Path to config file
            
        Returns:
            Configuration dictionary
        """
        try:
            with open(config_path, 'r') as f:
                config = yaml.safe_load(f)
            
            # Replace environment variables in config
            config = self._replace_env_vars(config)
            
            return config
        except FileNotFoundError:
            logger.error(f"Configuration file not found: {config_path}")
            raise
        except yaml.YAMLError as e:
            logger.error(f"Failed to parse configuration: {e}")
            raise
    
    def _replace_env_vars(self, obj: Any) -> Any:
        """Recursively replace ${VAR} with environment variables.
        
        Args:
            obj: Object to process
            
        Returns:
            Processed object
        """
        if isinstance(obj, dict):
            return {k: self._replace_env_vars(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._replace_env_vars(item) for item in obj]
        elif isinstance(obj, str) and obj.startswith('${') and obj.endswith('}'):
            var_name = obj[2:-1]
            return os.getenv(var_name, obj)
        return obj
    
    def _setup_databases(self) -> None:
        """Initialize database connections and components."""
        databases = self.config.get('databases', [])
        monitoring_config = self.config.get('monitoring', {})
        query_killer_config = self.config.get('query_killer', {})
        
        for db_config in databases:
            db_name = db_config['name']
            
            try:
                # Create connector
                connector = create_connector(db_config)
                connector.connect()
                self.connectors[db_name] = connector
                
                # Create query monitor
                query_monitor = QueryMonitor(connector, monitoring_config)
                self.query_monitors[db_name] = query_monitor
                
                # Create query killer
                query_killer = QueryKiller(connector, query_killer_config)
                self.query_killers[db_name] = query_killer
                
                # Create metrics exporter
                metrics_exporter = MetricsExporter(db_name)
                self.metrics_exporters[db_name] = metrics_exporter
                
                logger.info(f"Setup complete for database: {db_name}")
            except Exception as e:
                logger.error(f"Failed to setup database {db_name}: {e}")
    
    def start_monitoring(self, database: Optional[str] = None) -> None:
        """Start continuous monitoring.
        
        Args:
            database: Specific database to monitor (None for all)
        """
        databases = [database] if database else self.query_monitors.keys()
        
        for db_name in databases:
            if db_name in self.query_monitors:
                self.query_monitors[db_name].start()
                logger.info(f"Started monitoring for {db_name}")
    
    def stop_monitoring(self, database: Optional[str] = None) -> None:
        """Stop continuous monitoring.
        
        Args:
            database: Specific database to stop (None for all)
        """
        databases = [database] if database else self.query_monitors.keys()
        
        for db_name in databases:
            if db_name in self.query_monitors:
                self.query_monitors[db_name].stop()
                logger.info(f"Stopped monitoring for {db_name}")
    
    def get_health(self, database: str) -> Dict[str, Any]:
        """Get health status for a database.
        
        Args:
            database: Database name
            
        Returns:
            Health status dictionary
        """
        if database not in self.connectors:
            raise ValueError(f"Unknown database: {database}")
        
        connector = self.connectors[database]
        monitoring_config = self.config.get('monitoring', {})
        
        health = connector.get_health(
            slow_query_threshold_ms=monitoring_config.get('slow_query_threshold_ms', 1000)
        )
        
        # Update metrics
        exporter = self.metrics_exporters[database]
        exporter.update_health_metrics(health.is_healthy, len(health.issues))
        exporter.update_connection_pool_metrics({
            'utilization_percentage': health.connection_pool_stats.utilization_percentage,
            'active_connections': health.connection_pool_stats.active_connections,
            'idle_connections': health.connection_pool_stats.idle_connections,
            'max_connections': health.connection_pool_stats.max_connections
        })
        
        for replica in health.replication_stats:
            exporter.update_replication_metrics(
                replica.replica_name,
                replica.lag_seconds,
                replica.lag_bytes
            )
        
        return {
            'database': database,
            'timestamp': health.timestamp.isoformat(),
            'is_healthy': health.is_healthy,
            'issues': health.issues,
            'slow_queries': health.slow_query_count,
            'very_slow_queries': health.very_slow_query_count,
            'connection_pool': {
                'total': health.connection_pool_stats.total_connections,
                'active': health.connection_pool_stats.active_connections,
                'idle': health.connection_pool_stats.idle_connections,
                'max': health.connection_pool_stats.max_connections,
                'utilization_pct': health.connection_pool_stats.utilization_percentage
            },
            'replication': [
                {
                    'replica': r.replica_name,
                    'lag_seconds': r.lag_seconds,
                    'lag_bytes': r.lag_bytes,
                    'is_replicating': r.is_replicating,
                    'error': r.last_error
                }
                for r in health.replication_stats
            ]
        }
    
    def analyze_indexes(self, database: str) -> List[Dict[str, Any]]:
        """Get index recommendations for a database.
        
        Args:
            database: Database name
            
        Returns:
            List of index recommendations
        """
        if database not in self.connectors:
            raise ValueError(f"Unknown database: {database}")
        
        connector = self.connectors[database]
        config = self.config.get('index_optimizer', {})
        
        recommendations = connector.analyze_indexes(
            min_table_size_mb=config.get('min_table_size_mb', 10)
        )
        
        # Update metrics
        exporter = self.metrics_exporters[database]
        unused = connector.get_unused_indexes()
        exporter.update_index_metrics(len(recommendations), len(unused))
        
        return [
            {
                'table': rec.table_name,
                'columns': rec.columns,
                'type': rec.index_type,
                'create_statement': rec.create_statement,
                'estimated_size_mb': rec.estimated_size_mb,
                'estimated_improvement_pct': rec.estimated_improvement_percentage,
                'reason': rec.reason,
                'examples': rec.query_examples
            }
            for rec in recommendations
        ]
    
    def kill_runaway_queries(self, database: str, dry_run: bool = True) -> List[Dict[str, Any]]:
        """Kill runaway queries on a database.
        
        Args:
            database: Database name
            dry_run: If True, only simulate kills
            
        Returns:
            List of kill results
        """
        if database not in self.query_killers:
            raise ValueError(f"Unknown database: {database}")
        
        killer = self.query_killers[database]
        results = killer.kill_runaway_queries(dry_run=dry_run, force=False)
        
        # Update metrics for actual kills
        if not dry_run:
            exporter = self.metrics_exporters[database]
            for result in results:
                if result['success'] and result['action'] == 'killed':
                    exporter.record_query_killed(result.get('reason', 'unknown'))
        
        return results
    
    def get_metrics(self, database: str) -> bytes:
        """Get Prometheus metrics for a database.
        
        Args:
            database: Database name
            
        Returns:
            Metrics in Prometheus format
        """
        if database not in self.metrics_exporters:
            raise ValueError(f"Unknown database: {database}")
        
        return self.metrics_exporters[database].generate_metrics()
    
    def shutdown(self) -> None:
        """Shutdown all database connections and monitoring."""
        logger.info("Shutting down database monitor...")
        
        # Stop monitoring
        self.stop_monitoring()
        
        # Disconnect all databases
        for db_name, connector in self.connectors.items():
            try:
                connector.disconnect()
                logger.info(f"Disconnected from {db_name}")
            except Exception as e:
                logger.error(f"Error disconnecting from {db_name}: {e}")
        
        logger.info("Database monitor shutdown complete")
