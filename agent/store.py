"""Read the PHP dashboard's SQLite schema; keep agent state in the same volume."""
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

PATH = '/var/www/data/inventory.sqlite'


@contextmanager
def connect():
    db = sqlite3.connect(PATH, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA busy_timeout=5000')
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('CREATE TABLE IF NOT EXISTS agent_messages (chat_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL)')
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def setting(key, default=''):
    with connect() as db:
        row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        return row['value'] if row else default


def put_setting(key, value):
    with connect() as db:
        db.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, str(value)))


def history(chat_id, limit=6):
    with connect() as db:
        rows = db.execute('SELECT role,content FROM agent_messages WHERE chat_id=? ORDER BY rowid DESC LIMIT ?', (str(chat_id), limit)).fetchall()
    return [dict(row) for row in reversed(rows)]


def remember(chat_id, question, reply):
    with connect() as db:
        now = datetime.now(timezone.utc).isoformat()
        db.executemany('INSERT INTO agent_messages(chat_id,role,content,created_at) VALUES(?,?,?,?)',
                       [(str(chat_id), 'user', question[:400], now), (str(chat_id), 'assistant', reply[:1800], now)])
        db.execute('DELETE FROM agent_messages WHERE rowid IN (SELECT rowid FROM agent_messages WHERE chat_id=? ORDER BY rowid DESC LIMIT -1 OFFSET 20)', (str(chat_id),))


def products():
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=30)
    with connect() as db:
        records = db.execute('SELECT * FROM products ORDER BY name').fetchall()
        result = []
        for row in records:
            item = dict(row)
            days = [0] * 30
            sales = db.execute('SELECT quantity,sold_at FROM sales WHERE product_id=? AND sold_at>=?',
                               (row['id'], start.isoformat()+'T00:00:00Z')).fetchall()
            for sale in sales:
                try:
                    age = (datetime.fromisoformat(sale['sold_at'].replace('Z', '+00:00')).date() - start).days
                except ValueError:
                    continue
                if 0 <= age < 30:
                    days[age] += sale['quantity']
            avg30 = sum(days) / 30
            avg7 = sum(days[-7:]) / 7
            rate = .65*avg7 + .35*avg30 if sum(days) else float(row['baseline'])
            stddev = math.sqrt(sum((x-avg30)**2 for x in days)/30) if sum(days) else max(.2, rate*.25)
            safety = math.ceil(1.65*stddev*math.sqrt(row['lead_days']))
            reorder_at = max(row['minimum'], math.ceil(rate*row['lead_days']+safety))
            target = max(reorder_at, math.ceil(rate*(row['lead_days']+7)+safety))
            item.update(daily_demand=round(rate, 2), reorder_point=reorder_at,
                        suggested_order=max(1, target-row['quantity']) if row['quantity'] <= reorder_at else 0,
                        days_left=round(row['quantity']/rate, 1) if rate else None,
                        status='Restock' if row['quantity'] <= reorder_at else 'Healthy',
                        reason=f'{rate:.2f} units/day; {row["lead_days"]}-day supplier lead time; {safety} safety units.')
            result.append(item)
    return result


def sales_summary():
    since = (datetime.now(timezone.utc).date()-timedelta(days=7)).isoformat()+'T00:00:00Z'
    with connect() as db:
        rows = db.execute('SELECT p.name,SUM(s.quantity) AS units FROM sales s JOIN products p ON p.id=s.product_id WHERE s.sold_at>=? GROUP BY p.id ORDER BY units DESC', (since,)).fetchall()
    return [dict(row) for row in rows]
