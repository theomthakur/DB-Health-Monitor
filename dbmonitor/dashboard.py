"""Flask web dashboard and REST API."""
import logging
from flask import Flask, jsonify, request, render_template_string
from flask_cors import CORS
from prometheus_client import generate_latest
from typing import Dict, Any
import os

from dbmonitor import DatabaseMonitor

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Initialize Flask app
app = Flask(__name__)
CORS(app)

# Initialize database monitor
config_path = os.getenv('CONFIG_PATH', 'config.yaml')
monitor = DatabaseMonitor(config_path)


# HTML template for simple dashboard
DASHBOARD_HTML = """
<!DOCTYPE html>
<html>
<head>
    <title>Database Health Monitor</title>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #0f172a;
            color: #e2e8f0;
            padding: 20px;
        }
        .container { max-width: 1400px; margin: 0 auto; }
        h1 { margin-bottom: 30px; color: #60a5fa; }
        .database-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(350px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }
        .card {
            background: #1e293b;
            border-radius: 8px;
            padding: 20px;
            border: 1px solid #334155;
        }
        .card h2 {
            color: #60a5fa;
            margin-bottom: 15px;
            font-size: 18px;
        }
        .status {
            display: inline-block;
            padding: 4px 12px;
            border-radius: 4px;
            font-size: 14px;
            font-weight: 600;
        }
        .status.healthy { background: #065f46; color: #6ee7b7; }
        .status.unhealthy { background: #7f1d1d; color: #fca5a5; }
        .metric {
            display: flex;
            justify-content: space-between;
            padding: 8px 0;
            border-bottom: 1px solid #334155;
        }
        .metric:last-child { border-bottom: none; }
        .metric-label { color: #94a3b8; }
        .metric-value { font-weight: 600; color: #e2e8f0; }
        .issue {
            background: #7f1d1d;
            color: #fca5a5;
            padding: 8px 12px;
            border-radius: 4px;
            margin: 5px 0;
            font-size: 14px;
        }
        .btn {
            background: #3b82f6;
            color: white;
            border: none;
            padding: 10px 20px;
            border-radius: 6px;
            cursor: pointer;
            font-size: 14px;
            margin: 5px;
        }
        .btn:hover { background: #2563eb; }
        .btn-danger { background: #dc2626; }
        .btn-danger:hover { background: #b91c1c; }
        #refresh-status { color: #94a3b8; font-size: 14px; margin-left: 10px; }
        .empty-state {
            background: #0b1220;
            border: 1px dashed #334155;
            border-radius: 8px;
            padding: 24px;
            color: #94a3b8;
            text-align: center;
        }
        .empty-state h3 { color: #60a5fa; margin-bottom: 8px; }
        .empty-state p { margin: 6px 0; }
        .code {
            background: #111827;
            border: 1px solid #1f2937;
            padding: 10px 12px;
            border-radius: 6px;
            display: inline-block;
            font-family: SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
            color: #e5e7eb;
        }
    </style>
</head>
<body>
    <div class="container">
        <h1>🔍 Database Health Monitor</h1>
        
        <div style="margin-bottom: 20px;">
            <button class="btn" onclick="refreshData()">Refresh</button>
            <span id="refresh-status">Last updated: Never</span>
        </div>
        
        <div id="databases" class="database-grid"></div>
    </div>
    
    <script>
        async function refreshData() {
            const statusEl = document.getElementById('refresh-status');
            statusEl.textContent = 'Refreshing...';
            
            try {
                const response = await fetch('/api/v1/health');
                const databases = await response.json();
                
                const container = document.getElementById('databases');
                container.innerHTML = '';
                
                const entries = Object.entries(databases);
                if (entries.length === 0) {
                    const empty = document.createElement('div');
                    empty.className = 'empty-state';
                    empty.innerHTML = `
                        <h3>No databases configured</h3>
                        <p>Add entries to <span class="code">config.yaml</span> under <span class="code">databases:</span></p>
                        <p class="code">- name: prod-db · type: postgresql · host: localhost · port: 5432</p>
                        <p>Then restart: <span class="code">python -m dbmonitor.dashboard</span></p>
                        <p>Need drivers? Install: <span class="code">pip install psycopg2-binary PyMySQL</span></p>
                    `;
                    container.appendChild(empty);
                } else {
                    for (const [dbName, health] of entries) {
                        const card = createDatabaseCard(dbName, health);
                        container.appendChild(card);
                    }
                }
                
                const now = new Date().toLocaleTimeString();
                statusEl.textContent = `Last updated: ${now}`;
            } catch (error) {
                console.error('Failed to refresh:', error);
                statusEl.textContent = 'Error refreshing data';
            }
        }
        
        function createDatabaseCard(name, health) {
            const card = document.createElement('div');
            card.className = 'card';
            
            const statusClass = health.is_healthy ? 'healthy' : 'unhealthy';
            const statusText = health.is_healthy ? '✓ Healthy' : '⚠ Issues';
            
            let issuesHtml = '';
            if (health.issues && health.issues.length > 0) {
                issuesHtml = '<div style="margin-top: 15px;">';
                health.issues.forEach(issue => {
                    issuesHtml += `<div class="issue">${issue}</div>`;
                });
                issuesHtml += '</div>';
            }
            
            card.innerHTML = `
                <h2>${name}</h2>
                <div style="margin-bottom: 15px;">
                    <span class="status ${statusClass}">${statusText}</span>
                </div>
                
                <div class="metric">
                    <span class="metric-label">Slow Queries</span>
                    <span class="metric-value">${health.slow_queries || 0}</span>
                </div>
                <div class="metric">
                    <span class="metric-label">Connection Pool</span>
                    <span class="metric-value">${health.connection_pool?.utilization_pct?.toFixed(1) || 0}%</span>
                </div>
                <div class="metric">
                    <span class="metric-label">Active Connections</span>
                    <span class="metric-value">${health.connection_pool?.active || 0} / ${health.connection_pool?.max || 0}</span>
                </div>
                ${health.replication && health.replication.length > 0 ? `
                <div class="metric">
                    <span class="metric-label">Replication Lag</span>
                    <span class="metric-value">${health.replication[0].lag_seconds.toFixed(2)}s</span>
                </div>
                ` : ''}
                
                ${issuesHtml}
            `;
            
            return card;
        }
        
        // Auto-refresh every 30 seconds
        setInterval(refreshData, 30000);
        
        // Initial load
        refreshData();
    </script>
</body>
</html>
"""


@app.route('/')
def index():
    """Serve the dashboard."""
    return render_template_string(DASHBOARD_HTML)


@app.route('/api/v1/health', methods=['GET'])
def get_all_health():
    """Get health status for all databases."""
    try:
        database = request.args.get('database')
        
        if database:
            # Single database
            health = monitor.get_health(database)
            return jsonify({database: health})
        else:
            # All databases
            all_health = {}
            for db_name in monitor.connectors.keys():
                try:
                    all_health[db_name] = monitor.get_health(db_name)
                except Exception as e:
                    logger.error(f"Failed to get health for {db_name}: {e}")
                    all_health[db_name] = {
                        'error': str(e),
                        'is_healthy': False
                    }
            return jsonify(all_health)
    except Exception as e:
        logger.error(f"Error in get_all_health: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/v1/queries/slow', methods=['GET'])
def get_slow_queries():
    """Get slow queries for a database."""
    try:
        database = request.args.get('database')
        limit = int(request.args.get('limit', 50))
        
        if not database:
            return jsonify({'error': 'database parameter required'}), 400
        
        if database not in monitor.query_monitors:
            return jsonify({'error': f'Unknown database: {database}'}), 404
        
        queries = monitor.query_monitors[database].get_slow_queries(limit=limit)
        
        return jsonify({
            'database': database,
            'count': len(queries),
            'queries': [
                {
                    'query_id': q.query_id,
                    'query_text': q.query_text[:500],
                    'duration_ms': q.duration_ms,
                    'user': q.user,
                    'database': q.database
                }
                for q in queries
            ]
        })
    except Exception as e:
        logger.error(f"Error in get_slow_queries: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/v1/queries/running', methods=['GET'])
def get_running_queries():
    """Get currently running queries."""
    try:
        database = request.args.get('database')
        
        if not database:
            return jsonify({'error': 'database parameter required'}), 400
        
        if database not in monitor.query_monitors:
            return jsonify({'error': f'Unknown database: {database}'}), 404
        
        queries = monitor.query_monitors[database].get_running_queries()
        
        return jsonify({
            'database': database,
            'count': len(queries),
            'queries': [
                {
                    'query_id': q.query_id,
                    'query_text': q.query_text[:500],
                    'duration_ms': q.duration_ms,
                    'user': q.user,
                    'state': q.state
                }
                for q in queries
            ]
        })
    except Exception as e:
        logger.error(f"Error in get_running_queries: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/v1/optimize/indexes', methods=['GET'])
def get_index_recommendations():
    """Get index optimization recommendations."""
    try:
        database = request.args.get('database')
        
        if not database:
            return jsonify({'error': 'database parameter required'}), 400
        
        recommendations = monitor.analyze_indexes(database)
        
        return jsonify({
            'database': database,
            'count': len(recommendations),
            'recommendations': recommendations
        })
    except Exception as e:
        logger.error(f"Error in get_index_recommendations: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/v1/queries/kill', methods=['POST'])
def kill_queries():
    """Kill runaway queries."""
    try:
        data = request.json or {}
        database = data.get('database')
        dry_run = data.get('dry_run', True)
        
        if not database:
            return jsonify({'error': 'database parameter required'}), 400
        
        results = monitor.kill_runaway_queries(database, dry_run=dry_run)
        
        return jsonify({
            'database': database,
            'dry_run': dry_run,
            'results': results
        })
    except Exception as e:
        logger.error(f"Error in kill_queries: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/v1/queries/pending-kill', methods=['GET'])
def get_pending_kills():
    """Get queries that would be killed."""
    try:
        database = request.args.get('database')
        
        if not database:
            return jsonify({'error': 'database parameter required'}), 400
        
        if database not in monitor.query_killers:
            return jsonify({'error': f'Unknown database: {database}'}), 404
        
        candidates = monitor.query_killers[database].get_queries_pending_kill()
        
        return jsonify({
            'database': database,
            'count': len(candidates),
            'candidates': candidates
        })
    except Exception as e:
        logger.error(f"Error in get_pending_kills: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/metrics', methods=['GET'])
def prometheus_metrics():
    """Expose Prometheus metrics."""
    try:
        database = request.args.get('database')
        
        if database and database in monitor.metrics_exporters:
            metrics = monitor.get_metrics(database)
        else:
            # Combine metrics from all databases
            all_metrics = []
            for db_name in monitor.metrics_exporters.keys():
                try:
                    metrics = monitor.get_metrics(db_name)
                    all_metrics.append(metrics)
                except Exception as e:
                    logger.error(f"Error getting metrics for {db_name}: {e}")
            
            metrics = b'\n'.join(all_metrics)
        
        return metrics, 200, {'Content-Type': 'text/plain; charset=utf-8'}
    except Exception as e:
        logger.error(f"Error in prometheus_metrics: {e}")
        return str(e), 500


@app.route('/api/v1/databases', methods=['GET'])
def list_databases():
    """List all configured databases."""
    try:
        databases = []
        for db_name, connector in monitor.connectors.items():
            databases.append({
                'name': db_name,
                'type': connector.config.get('type'),
                'host': connector.host,
                'port': connector.port
            })
        
        return jsonify({'databases': databases})
    except Exception as e:
        logger.error(f"Error in list_databases: {e}")
        return jsonify({'error': str(e)}), 500


def main():
    """Run the Flask application."""
    dashboard_config = monitor.config.get('dashboard', {})
    host = dashboard_config.get('host', '0.0.0.0')
    port = dashboard_config.get('port', 5000)
    debug = dashboard_config.get('debug', False)
    
    logger.info(f"Starting dashboard on {host}:{port}")
    
    try:
        # Start monitoring
        monitor.start_monitoring()
        
        # Run Flask app
        app.run(host=host, port=port, debug=debug)
    finally:
        # Cleanup
        monitor.shutdown()


if __name__ == '__main__':
    main()
