"""Query killer module for safely terminating runaway queries."""
import logging
from typing import List, Dict, Any, Optional, Set
from datetime import datetime
import re

from .connectors import DatabaseConnector
from .connectors.base import QueryInfo

logger = logging.getLogger(__name__)


class QueryKiller:
    """Safely kills runaway database queries based on configurable rules."""
    
    def __init__(self, connector: DatabaseConnector, config: Dict[str, Any]):
        """Initialize query killer.
        
        Args:
            connector: Database connector instance
            config: Query killer configuration
        """
        self.connector = connector
        self.config = config
        
        # Configuration
        self.enabled = config.get('enabled', False)
        self.dry_run = config.get('dry_run', True)
        self.max_execution_time = config.get('max_execution_time_seconds', 300)
        self.max_idle_time = config.get('max_idle_time_seconds', 600)
        self.require_confirmation = config.get('require_confirmation', True)
        
        # Exclusions
        self.exclude_users = set(config.get('exclude_users', []))
        self.exclude_databases = set(config.get('exclude_databases', []))
        self.exclude_patterns = [
            re.compile(pattern, re.IGNORECASE) 
            for pattern in config.get('exclude_query_patterns', [])
        ]
        
        # Rate limiting
        self.max_kills_per_minute = config.get('max_kills_per_minute', 5)
        self.cooldown_period = config.get('cooldown_period_seconds', 60)
        self._recent_kills: List[datetime] = []
    
    def should_kill_query(self, query: QueryInfo) -> tuple[bool, str]:
        """Determine if a query should be killed.
        
        Args:
            query: Query information
            
        Returns:
            Tuple of (should_kill: bool, reason: str)
        """
        # Check if enabled
        if not self.enabled:
            return False, "Query killer is disabled"
        
        # Check excluded users
        if query.user in self.exclude_users:
            return False, f"User {query.user} is excluded"
        
        # Check excluded databases
        if query.database in self.exclude_databases:
            return False, f"Database {query.database} is excluded"
        
        # Check excluded query patterns
        for pattern in self.exclude_patterns:
            if pattern.search(query.query_text):
                return False, f"Query matches excluded pattern: {pattern.pattern}"
        
        # Check execution time
        duration_seconds = query.duration_ms / 1000
        if duration_seconds > self.max_execution_time:
            return True, f"Query exceeded max execution time: {duration_seconds:.1f}s > {self.max_execution_time}s"
        
        # Check idle time (if applicable)
        if query.state == 'idle in transaction' and duration_seconds > self.max_idle_time:
            return True, f"Idle transaction exceeded max time: {duration_seconds:.1f}s > {self.max_idle_time}s"
        
        return False, "Query is within acceptable limits"
    
    def kill_query(
        self, 
        query: QueryInfo, 
        dry_run: Optional[bool] = None,
        force: bool = False
    ) -> Dict[str, Any]:
        """Kill a single query.
        
        Args:
            query: Query to kill
            dry_run: Override config dry_run setting
            force: Skip confirmation requirement
            
        Returns:
            Result dictionary with status and details
        """
        if dry_run is None:
            dry_run = self.dry_run
        
        # Check if we should kill this query
        should_kill, reason = self.should_kill_query(query)
        
        if not should_kill:
            return {
                'success': False,
                'query_id': query.query_id,
                'reason': reason,
                'action': 'skipped'
            }
        
        # Check rate limiting
        if not self._check_rate_limit():
            return {
                'success': False,
                'query_id': query.query_id,
                'reason': 'Rate limit exceeded',
                'action': 'rate_limited'
            }
        
        # Check confirmation requirement
        if self.require_confirmation and not force:
            return {
                'success': False,
                'query_id': query.query_id,
                'reason': 'Confirmation required',
                'action': 'pending_confirmation',
                'query_details': {
                    'query_text': query.query_text[:200],
                    'duration_ms': query.duration_ms,
                    'user': query.user,
                    'database': query.database
                }
            }
        
        # Perform the kill
        try:
            success = self.connector.kill_query(query.query_id, dry_run=dry_run)
            
            if success:
                self._record_kill()
                action = 'dry_run' if dry_run else 'killed'
                logger.info(
                    f"{'[DRY RUN] ' if dry_run else ''}Killed query {query.query_id}: {reason}"
                )
                return {
                    'success': True,
                    'query_id': query.query_id,
                    'reason': reason,
                    'action': action,
                    'query_text': query.query_text[:200],
                    'duration_ms': query.duration_ms
                }
            else:
                return {
                    'success': False,
                    'query_id': query.query_id,
                    'reason': 'Failed to kill query',
                    'action': 'failed'
                }
        except Exception as e:
            logger.error(f"Error killing query {query.query_id}: {e}")
            return {
                'success': False,
                'query_id': query.query_id,
                'reason': str(e),
                'action': 'error'
            }
    
    def kill_runaway_queries(
        self, 
        dry_run: Optional[bool] = None,
        force: bool = False
    ) -> List[Dict[str, Any]]:
        """Find and kill all runaway queries.
        
        Args:
            dry_run: Override config dry_run setting
            force: Skip confirmation requirement for all queries
            
        Returns:
            List of kill results
        """
        if dry_run is None:
            dry_run = self.dry_run
        
        # Get all running queries
        running_queries = self.connector.get_running_queries()
        
        results = []
        for query in running_queries:
            result = self.kill_query(query, dry_run=dry_run, force=force)
            if result['action'] in ['killed', 'dry_run', 'pending_confirmation']:
                results.append(result)
        
        if results:
            killed_count = sum(1 for r in results if r['action'] == 'killed')
            dry_run_count = sum(1 for r in results if r['action'] == 'dry_run')
            pending_count = sum(1 for r in results if r['action'] == 'pending_confirmation')
            
            logger.info(
                f"Query killer summary: "
                f"{killed_count} killed, {dry_run_count} dry-run, {pending_count} pending confirmation"
            )
        
        return results
    
    def get_queries_pending_kill(self) -> List[Dict[str, Any]]:
        """Get queries that would be killed (without killing them).
        
        Returns:
            List of queries with kill justification
        """
        running_queries = self.connector.get_running_queries()
        
        candidates = []
        for query in running_queries:
            should_kill, reason = self.should_kill_query(query)
            if should_kill:
                candidates.append({
                    'query_id': query.query_id,
                    'query_text': query.query_text[:200],
                    'duration_ms': query.duration_ms,
                    'user': query.user,
                    'database': query.database,
                    'state': query.state,
                    'reason': reason
                })
        
        return candidates
    
    def _check_rate_limit(self) -> bool:
        """Check if rate limit allows more kills.
        
        Returns:
            True if within rate limit, False otherwise
        """
        now = datetime.now()
        
        # Clean up old kills outside the window
        cutoff = now.timestamp() - 60  # 1 minute window
        self._recent_kills = [
            kill_time for kill_time in self._recent_kills
            if kill_time.timestamp() > cutoff
        ]
        
        # Check if we're within limit
        return len(self._recent_kills) < self.max_kills_per_minute
    
    def _record_kill(self) -> None:
        """Record a query kill for rate limiting."""
        self._recent_kills.append(datetime.now())
    
    def get_statistics(self) -> Dict[str, Any]:
        """Get query killer statistics.
        
        Returns:
            Dictionary with statistics
        """
        return {
            'enabled': self.enabled,
            'dry_run': self.dry_run,
            'max_execution_time_seconds': self.max_execution_time,
            'recent_kills': len(self._recent_kills),
            'rate_limit_remaining': max(0, self.max_kills_per_minute - len(self._recent_kills)),
            'excluded_users': list(self.exclude_users),
            'excluded_databases': list(self.exclude_databases)
        }
