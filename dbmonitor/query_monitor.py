"""Query performance monitoring module."""
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
from dataclasses import dataclass, asdict
import threading
import time

from .connectors import DatabaseConnector
from .connectors.base import QueryInfo

logger = logging.getLogger(__name__)


@dataclass
class QueryPattern:
    """Represents a query pattern for analysis."""
    pattern_id: str
    query_template: str
    execution_count: int
    avg_duration_ms: float
    max_duration_ms: float
    total_duration_ms: float
    last_seen: datetime
    databases: List[str]


class QueryMonitor:
    """Monitors and analyzes database query performance."""
    
    def __init__(self, connector: DatabaseConnector, config: Dict[str, Any]):
        """Initialize query monitor.
        
        Args:
            connector: Database connector instance
            config: Monitoring configuration
        """
        self.connector = connector
        self.config = config
        self.slow_query_threshold_ms = config.get('slow_query_threshold_ms', 1000)
        self.very_slow_threshold_ms = config.get('very_slow_query_threshold_ms', 5000)
        self.check_interval = config.get('health_check_interval', 30)
        
        self._running = False
        self._monitor_thread: Optional[threading.Thread] = None
        self._query_history: List[QueryInfo] = []
        self._max_history = 10000
    
    def start(self) -> None:
        """Start continuous monitoring."""
        if self._running:
            logger.warning("Query monitor is already running")
            return
        
        self._running = True
        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()
        logger.info(f"Started query monitor for {self.connector.name}")
    
    def stop(self) -> None:
        """Stop continuous monitoring."""
        self._running = False
        if self._monitor_thread:
            self._monitor_thread.join(timeout=5)
        logger.info(f"Stopped query monitor for {self.connector.name}")
    
    def _monitor_loop(self) -> None:
        """Main monitoring loop."""
        while self._running:
            try:
                self._check_queries()
                time.sleep(self.check_interval)
            except Exception as e:
                logger.error(f"Error in monitor loop: {e}")
                time.sleep(5)  # Back off on error
    
    def _check_queries(self) -> None:
        """Check for slow queries and update history."""
        try:
            slow_queries = self.connector.get_slow_queries(
                threshold_ms=self.slow_query_threshold_ms,
                limit=100
            )
            
            # Add to history
            self._query_history.extend(slow_queries)
            
            # Trim history if needed
            if len(self._query_history) > self._max_history:
                self._query_history = self._query_history[-self._max_history:]
            
            # Log very slow queries
            very_slow = [q for q in slow_queries if q.duration_ms >= self.very_slow_threshold_ms]
            if very_slow:
                logger.warning(
                    f"Found {len(very_slow)} very slow queries (>{self.very_slow_threshold_ms}ms) "
                    f"on {self.connector.name}"
                )
                for query in very_slow[:5]:  # Log top 5
                    logger.warning(
                        f"  Query {query.query_id}: {query.duration_ms:.0f}ms - "
                        f"{query.query_text[:100]}..."
                    )
        except Exception as e:
            logger.error(f"Failed to check queries: {e}")
    
    def get_slow_queries(
        self, 
        threshold_ms: Optional[int] = None,
        limit: int = 50
    ) -> List[QueryInfo]:
        """Get recent slow queries.
        
        Args:
            threshold_ms: Minimum duration threshold (uses config default if None)
            limit: Maximum number of queries to return
            
        Returns:
            List of slow queries
        """
        if threshold_ms is None:
            threshold_ms = self.slow_query_threshold_ms
        
        # Get from connector
        return self.connector.get_slow_queries(threshold_ms=threshold_ms, limit=limit)
    
    def get_running_queries(self) -> List[QueryInfo]:
        """Get all currently running queries.
        
        Returns:
            List of running queries
        """
        return self.connector.get_running_queries()
    
    def get_long_running_queries(self, threshold_seconds: int = 300) -> List[QueryInfo]:
        """Get queries running longer than threshold.
        
        Args:
            threshold_seconds: Minimum duration in seconds
            
        Returns:
            List of long-running queries
        """
        running = self.get_running_queries()
        threshold_ms = threshold_seconds * 1000
        return [q for q in running if q.duration_ms >= threshold_ms]
    
    def get_query_statistics(self) -> Dict[str, Any]:
        """Get statistical summary of query performance.
        
        Returns:
            Dictionary with query statistics
        """
        if not self._query_history:
            return {
                'total_queries': 0,
                'slow_queries': 0,
                'very_slow_queries': 0,
                'avg_duration_ms': 0.0,
                'max_duration_ms': 0.0,
                'p50_duration_ms': 0.0,
                'p95_duration_ms': 0.0,
                'p99_duration_ms': 0.0
            }
        
        durations = sorted([q.duration_ms for q in self._query_history])
        total = len(durations)
        
        def percentile(data: List[float], p: float) -> float:
            idx = int(len(data) * p)
            return data[min(idx, len(data) - 1)]
        
        slow_count = sum(1 for d in durations if d >= self.slow_query_threshold_ms)
        very_slow_count = sum(1 for d in durations if d >= self.very_slow_threshold_ms)
        
        return {
            'total_queries': total,
            'slow_queries': slow_count,
            'very_slow_queries': very_slow_count,
            'avg_duration_ms': sum(durations) / total,
            'max_duration_ms': max(durations),
            'p50_duration_ms': percentile(durations, 0.50),
            'p95_duration_ms': percentile(durations, 0.95),
            'p99_duration_ms': percentile(durations, 0.99)
        }
    
    def analyze_query_patterns(self, lookback_hours: int = 24) -> List[QueryPattern]:
        """Analyze query patterns over time.
        
        Args:
            lookback_hours: Hours of history to analyze
            
        Returns:
            List of query patterns with statistics
        """
        # This is a simplified version
        # In production, you'd normalize queries and group by pattern
        cutoff = datetime.now() - timedelta(hours=lookback_hours)
        recent_queries = [q for q in self._query_history if q.start_time >= cutoff]
        
        if not recent_queries:
            return []
        
        # Group by query text (simplified - should normalize SQL)
        patterns: Dict[str, List[QueryInfo]] = {}
        for query in recent_queries:
            key = query.query_text[:200]  # Simplified grouping
            if key not in patterns:
                patterns[key] = []
            patterns[key].append(query)
        
        # Convert to QueryPattern objects
        result = []
        for query_text, queries in patterns.items():
            durations = [q.duration_ms for q in queries]
            databases = list(set(q.database for q in queries if q.database))
            
            pattern = QueryPattern(
                pattern_id=str(hash(query_text)),
                query_template=query_text,
                execution_count=len(queries),
                avg_duration_ms=sum(durations) / len(durations),
                max_duration_ms=max(durations),
                total_duration_ms=sum(durations),
                last_seen=max(q.start_time for q in queries),
                databases=databases
            )
            result.append(pattern)
        
        # Sort by total duration (most impactful queries first)
        result.sort(key=lambda p: p.total_duration_ms, reverse=True)
        return result
    
    def get_query_history(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Get recent query history.
        
        Args:
            limit: Maximum number of queries to return
            
        Returns:
            List of query dictionaries
        """
        queries = self._query_history[-limit:]
        return [asdict(q) for q in reversed(queries)]
