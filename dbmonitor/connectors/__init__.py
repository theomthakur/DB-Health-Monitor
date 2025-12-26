"""Database connector factory with lazy imports to avoid hard driver deps."""
from typing import Dict, Any
from .base import DatabaseConnector, DatabaseType


def create_connector(config: Dict[str, Any]) -> DatabaseConnector:
    """Factory function to create appropriate database connector.
    
    Uses lazy imports so projects without specific drivers installed
    can still run the dashboard/API when no databases are configured.
    """
    db_type = config.get('type', '').lower()

    if db_type == DatabaseType.POSTGRESQL.value:
        # Lazy import to avoid requiring psycopg2 unless needed
        from .postgresql import PostgreSQLConnector  # type: ignore
        return PostgreSQLConnector(config)
    elif db_type == DatabaseType.MYSQL.value:
        # Lazy import to avoid requiring PyMySQL unless needed
        from .mysql import MySQLConnector  # type: ignore
        return MySQLConnector(config)
    else:
        raise ValueError(f"Unsupported database type: {db_type}")


__all__ = [
    'DatabaseConnector',
    'DatabaseType',
    'create_connector'
]
