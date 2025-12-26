"""Command-line interface for database monitor."""
import click
import yaml
import json
from tabulate import tabulate
from colorama import init, Fore, Style
import sys

from dbmonitor import DatabaseMonitor

# Initialize colorama
init()


@click.group()
@click.option('--config', default='config.yaml', help='Path to configuration file')
@click.pass_context
def cli(ctx, config):
    """Database Health Monitor CLI."""
    ctx.ensure_object(dict)
    try:
        ctx.obj['monitor'] = DatabaseMonitor(config)
    except Exception as e:
        click.echo(f"{Fore.RED}Failed to initialize monitor: {e}{Style.RESET_ALL}", err=True)
        sys.exit(1)


@cli.command()
@click.option('--database', '-d', help='Specific database to check')
@click.pass_context
def health(ctx, database):
    """Check database health status."""
    monitor = ctx.obj['monitor']
    
    databases = [database] if database else list(monitor.connectors.keys())
    
    for db_name in databases:
        try:
            health_data = monitor.get_health(db_name)
            
            # Print header
            status_color = Fore.GREEN if health_data['is_healthy'] else Fore.RED
            status_text = "HEALTHY" if health_data['is_healthy'] else "UNHEALTHY"
            
            click.echo(f"\n{Fore.CYAN}{'='*60}{Style.RESET_ALL}")
            click.echo(f"{Fore.CYAN}Database: {Style.BRIGHT}{db_name}{Style.RESET_ALL}")
            click.echo(f"{Fore.CYAN}Status: {status_color}{status_text}{Style.RESET_ALL}")
            click.echo(f"{Fore.CYAN}{'='*60}{Style.RESET_ALL}\n")
            
            # Metrics table
            metrics_data = [
                ['Slow Queries', health_data['slow_queries']],
                ['Very Slow Queries', health_data['very_slow_queries']],
                ['Connection Pool Usage', f"{health_data['connection_pool']['utilization_pct']:.1f}%"],
                ['Active Connections', f"{health_data['connection_pool']['active']} / {health_data['connection_pool']['max']}"],
                ['Idle Connections', health_data['connection_pool']['idle']]
            ]
            
            click.echo(tabulate(metrics_data, headers=['Metric', 'Value'], tablefmt='simple'))
            
            # Replication info
            if health_data['replication']:
                click.echo(f"\n{Fore.YELLOW}Replication:{Style.RESET_ALL}")
                repl_data = [
                    [r['replica'], f"{r['lag_seconds']:.2f}s", 'Yes' if r['is_replicating'] else 'No']
                    for r in health_data['replication']
                ]
                click.echo(tabulate(repl_data, headers=['Replica', 'Lag', 'Replicating'], tablefmt='simple'))
            
            # Issues
            if health_data['issues']:
                click.echo(f"\n{Fore.RED}Issues:{Style.RESET_ALL}")
                for issue in health_data['issues']:
                    click.echo(f"  {Fore.RED}⚠{Style.RESET_ALL} {issue}")
            
        except Exception as e:
            click.echo(f"{Fore.RED}Error checking {db_name}: {e}{Style.RESET_ALL}", err=True)


@cli.command()
@click.option('--database', '-d', required=True, help='Database to analyze')
@click.option('--limit', '-l', default=10, help='Number of queries to show')
@click.pass_context
def slow_queries(ctx, database, limit):
    """Show slow queries."""
    monitor = ctx.obj['monitor']
    
    try:
        if database not in monitor.query_monitors:
            click.echo(f"{Fore.RED}Unknown database: {database}{Style.RESET_ALL}", err=True)
            return
        
        queries = monitor.query_monitors[database].get_slow_queries(limit=limit)
        
        if not queries:
            click.echo(f"{Fore.GREEN}No slow queries found!{Style.RESET_ALL}")
            return
        
        click.echo(f"\n{Fore.CYAN}Slow Queries for {database}:{Style.RESET_ALL}\n")
        
        for i, query in enumerate(queries[:limit], 1):
            click.echo(f"{Fore.YELLOW}{i}. Duration: {query.duration_ms:.0f}ms{Style.RESET_ALL}")
            click.echo(f"   User: {query.user} | Database: {query.database}")
            click.echo(f"   Query: {query.query_text[:150]}...")
            click.echo()
            
    except Exception as e:
        click.echo(f"{Fore.RED}Error: {e}{Style.RESET_ALL}", err=True)


@cli.command()
@click.option('--database', '-d', required=True, help='Database to analyze')
@click.pass_context
def optimize(ctx, database):
    """Get index optimization recommendations."""
    monitor = ctx.obj['monitor']
    
    try:
        recommendations = monitor.analyze_indexes(database)
        
        if not recommendations:
            click.echo(f"{Fore.GREEN}No index recommendations at this time.{Style.RESET_ALL}")
            return
        
        click.echo(f"\n{Fore.CYAN}Index Recommendations for {database}:{Style.RESET_ALL}\n")
        
        for i, rec in enumerate(recommendations, 1):
            click.echo(f"{Fore.YELLOW}{i}. Table: {rec['table']}{Style.RESET_ALL}")
            click.echo(f"   Columns: {', '.join(rec['columns'])}")
            click.echo(f"   Estimated Improvement: {rec['estimated_improvement_pct']:.0f}%")
            click.echo(f"   Estimated Size: {rec['estimated_size_mb']:.1f} MB")
            click.echo(f"   Reason: {rec['reason']}")
            click.echo(f"   {Fore.GREEN}SQL:{Style.RESET_ALL} {rec['create_statement']}")
            click.echo()
            
    except Exception as e:
        click.echo(f"{Fore.RED}Error: {e}{Style.RESET_ALL}", err=True)


@cli.command()
@click.option('--database', '-d', required=True, help='Database to check')
@click.option('--dry-run/--no-dry-run', default=True, help='Dry run mode')
@click.pass_context
def kill(ctx, database, dry_run):
    """Kill runaway queries."""
    monitor = ctx.obj['monitor']
    
    try:
        if database not in monitor.query_killers:
            click.echo(f"{Fore.RED}Unknown database: {database}{Style.RESET_ALL}", err=True)
            return
        
        # First, show what would be killed
        killer = monitor.query_killers[database]
        candidates = killer.get_queries_pending_kill()
        
        if not candidates:
            click.echo(f"{Fore.GREEN}No queries need to be killed.{Style.RESET_ALL}")
            return
        
        click.echo(f"\n{Fore.YELLOW}Queries to be killed:{Style.RESET_ALL}\n")
        
        for i, query in enumerate(candidates, 1):
            click.echo(f"{i}. ID: {query['query_id']} | Duration: {query['duration_ms']:.0f}ms")
            click.echo(f"   User: {query['user']} | Database: {query['database']}")
            click.echo(f"   Reason: {query['reason']}")
            click.echo(f"   Query: {query['query_text'][:100]}...")
            click.echo()
        
        if dry_run:
            click.echo(f"{Fore.CYAN}[DRY RUN] No queries were actually killed.{Style.RESET_ALL}")
        else:
            if not click.confirm('Do you want to proceed with killing these queries?'):
                click.echo("Aborted.")
                return
            
            results = monitor.kill_runaway_queries(database, dry_run=False)
            killed = [r for r in results if r['success'] and r['action'] == 'killed']
            
            click.echo(f"\n{Fore.GREEN}Killed {len(killed)} queries.{Style.RESET_ALL}")
            
    except Exception as e:
        click.echo(f"{Fore.RED}Error: {e}{Style.RESET_ALL}", err=True)


@cli.command()
@click.option('--database', '-d', help='Specific database')
@click.option('--format', '-f', type=click.Choice(['prometheus', 'json']), default='prometheus')
@click.pass_context
def metrics(ctx, database, format):
    """Export metrics."""
    monitor = ctx.obj['monitor']
    
    try:
        if format == 'prometheus':
            if database:
                metrics_data = monitor.get_metrics(database)
            else:
                all_metrics = []
                for db_name in monitor.metrics_exporters.keys():
                    all_metrics.append(monitor.get_metrics(db_name))
                metrics_data = b'\n'.join(all_metrics)
            
            click.echo(metrics_data.decode('utf-8'))
        else:
            # JSON format
            health_data = {}
            databases = [database] if database else list(monitor.connectors.keys())
            
            for db_name in databases:
                health_data[db_name] = monitor.get_health(db_name)
            
            click.echo(json.dumps(health_data, indent=2, default=str))
            
    except Exception as e:
        click.echo(f"{Fore.RED}Error: {e}{Style.RESET_ALL}", err=True)


@cli.command()
@click.pass_context
def list_databases(ctx):
    """List all configured databases."""
    monitor = ctx.obj['monitor']
    
    data = []
    for name, connector in monitor.connectors.items():
        data.append([
            name,
            connector.config.get('type'),
            connector.host,
            connector.port,
            connector.database
        ])
    
    click.echo(f"\n{Fore.CYAN}Configured Databases:{Style.RESET_ALL}\n")
    click.echo(tabulate(data, headers=['Name', 'Type', 'Host', 'Port', 'Database'], tablefmt='simple'))
    click.echo()


if __name__ == '__main__':
    cli(obj={})
