"""Isolated simulation of a buyer channel, with durable draft jobs."""
import hashlib
import logging
import secrets
import threading
import time
from datetime import datetime
from uuid import uuid4

from fastapi import HTTPException

from app.chat_limits import ChatLimitError, chat_slot
from app.database import BEIJING_TZ, ensure_columns, from_json, get_conn, get_model_profile_config, now_iso, to_json
from app.task_queue import claim_next_task, complete_task, enqueue_task, retry_task, task_lease
from tools.customer_service import sales_assistant


SOURCE = 'sales-inquiry'
WORKFLOW = 'sales-inquiry-draft'
QUIET_SECONDS = 5
MAX_WAIT_SECONDS = 20
RECENT_MESSAGES = 12


def clock():
    return datetime.now(BEIJING_TZ)


def ensure_schema(conn):
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS inquiry_demo_links (
            digest TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            thread TEXT NOT NULL, expires INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS inquiry_expiry ON inquiry_demo_links(expires);
        CREATE TABLE IF NOT EXISTS inquiry_demo_customers (
            thread TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL, company TEXT NOT NULL, country TEXT NOT NULL,
            created_at TEXT NOT NULL, last_seq INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS inquiry_owner_inbox ON inquiry_demo_customers(owner, last_seq DESC);
        CREATE TABLE IF NOT EXISTS inquiry_demo_posts (
            seq INTEGER PRIMARY KEY, thread TEXT NOT NULL REFERENCES inquiry_demo_customers(thread) ON DELETE CASCADE,
            id TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('customer','salesperson')),
            content TEXT NOT NULL, created_at TEXT NOT NULL, job_id TEXT, draft TEXT,
            UNIQUE(thread,id)
        );
        CREATE INDEX IF NOT EXISTS inquiry_history ON inquiry_demo_posts(thread,seq);
    ''')
    ensure_columns(conn, 'inquiry_demo_customers', {'memory': "TEXT NOT NULL DEFAULT '{}'", 'memory_revision': 'INTEGER NOT NULL DEFAULT 0'})
    stamp = now_iso()
    conn.execute('''INSERT OR IGNORE INTO workflows(id,name,description,definition_json,enabled,created_at,updated_at)
        VALUES (?,?,?,?,1,?,?)''', (WORKFLOW, '模拟询盘自动拟稿', '新消息触发示例查询，业务员确认后回复。',
                                    to_json({'steps': []}), stamp, stamp))


def invite(conn, owner, thread=None):
    if thread:
        contact(conn, owner, thread)
    ticket = secrets.token_urlsafe(32)
    now = int(time.time())
    conn.execute('DELETE FROM inquiry_demo_links WHERE expires<=?', (now,))
    conn.execute('INSERT INTO inquiry_demo_links VALUES (?,?,?,?)',
                 (hashlib.sha256(ticket.encode()).hexdigest(), owner, thread or str(uuid4()), now + 86400))
    return {'ticket': ticket}


def buyer_scope(conn, ticket):
    row = conn.execute('''SELECT link.owner,link.thread FROM inquiry_demo_links link
        JOIN users u ON u.id=link.owner AND u.enabled=1 WHERE link.digest=? AND link.expires>?''',
        (hashlib.sha256(ticket.encode()).hexdigest(), int(time.time()))).fetchone()
    if not row:
        raise HTTPException(404, '模拟窗口已失效，请从业务员工作台重新打开。')
    return row['owner'], row['thread']


def contact(conn, owner, thread):
    row = conn.execute('SELECT * FROM inquiry_demo_customers WHERE thread=? AND owner=?', (thread, owner)).fetchone()
    if not row:
        raise HTTPException(404, '未找到此会话。')
    return row


def inbox(conn, owner):
    rows = conn.execute('''SELECT c.thread,c.name,c.country,c.company,c.created_at,c.last_seq,
        p.content AS preview,p.created_at AS updated_at,p.role='customer' AS waiting,
        q.status AS job_status FROM inquiry_demo_customers c JOIN inquiry_demo_posts p ON p.seq=c.last_seq
        LEFT JOIN task_queue q ON q.id=p.job_id WHERE c.owner=? ORDER BY c.last_seq DESC''', (owner,))
    return [dict(row) for row in rows]


def timeline(conn, owner, thread, *, buyer=False, before=None):
    customer = contact(conn, owner, thread)
    rows = conn.execute('''SELECT seq,id,role,content,created_at FROM inquiry_demo_posts
        WHERE thread=? AND seq<? ORDER BY seq DESC LIMIT 51''', (thread, before or customer['last_seq'] + 1)).fetchall()
    result = dict(name=customer['name'], country=customer['country'], company=customer['company'],
                  items=[dict(row) for row in reversed(rows[:50])], more=len(rows) > 50)
    if not buyer and not before:
        last = conn.execute('''SELECT p.draft, q.status, q.error_message, q.payload_json FROM inquiry_demo_posts p
            LEFT JOIN task_queue q ON q.id=p.job_id WHERE p.thread=? AND p.role='customer'
            ORDER BY p.seq DESC LIMIT 1''', (thread,)).fetchone()
        batch = from_json(last['payload_json'], {})
        waiting = last['status'] == 'pending' and rows[0]['role'] == 'customer'
        remaining = max(0, batch.get('due', 0) - clock().timestamp()) if waiting else 0
        result.update(draft=from_json(last['draft']), status=last['status'], error=last['error_message'],
                      batch_count=batch.get('count', 1), wait_ms=round(remaining * 1000),
                      memory=from_json(customer['memory'], {}), memory_revision=customer['memory_revision'])
    return result


def queue_draft(conn, thread, seq, *, retry=False):
    now = clock()
    previous = conn.execute('''SELECT p.role, q.id, q.status, q.payload_json, q.attempt_count
        FROM inquiry_demo_posts p LEFT JOIN task_queue q ON q.id=p.job_id
        WHERE p.thread=? AND p.seq<=? ORDER BY p.seq DESC LIMIT 1''', (thread, seq if retry else seq - 1)).fetchone()
    prior = from_json(previous['payload_json'], {}) if previous and previous['role'] == 'customer' else {}
    merging = bool(prior and not retry and previous['status'] == 'pending' and previous['attempt_count'] == 0
                   and prior.get('due'))
    start = prior['started'] if merging else now.timestamp()
    due = min(start + MAX_WAIT_SECONDS, now.timestamp() + QUIET_SECONDS)
    if merging and prior['due'] <= now.timestamp():
        due = prior['due']
    carry = bool(prior and previous['status'] in ('running', 'pending') and not retry)
    count = prior.get('count', 1) if retry else 1
    if carry:
        count += prior.get('count', 1)
    payload = {'thread': thread, 'seq': seq, 'started': start, 'due': 0 if retry else due,
               'first': prior.get('first', seq) if carry or retry else seq, 'count': count}
    if merging:
        job_id = previous['id']
    else:
        job_id = enqueue_task(conn, source=SOURCE, source_key=f'inquiry:{seq}:{uuid4().hex}',
                              workflow_id=WORKFLOW, payload=payload, max_attempts=12)['id']
    run_after = None if retry else datetime.fromtimestamp(due, BEIJING_TZ).isoformat(timespec='microseconds')
    conn.execute("UPDATE task_queue SET payload_json=?,run_after=?,updated_at=? WHERE id=? AND status='pending'",
                 (to_json(payload), run_after, now_iso(), job_id))
    conn.execute('UPDATE inquiry_demo_posts SET job_id=? WHERE seq=?', (job_id, seq))


def draft_context(conn, thread, seq, first):
    recent = conn.execute('''SELECT id,role,content,created_at FROM inquiry_demo_posts
        WHERE thread=? AND seq<? ORDER BY seq DESC LIMIT ?''', (thread, first, RECENT_MESSAGES)).fetchall()[::-1]
    group = conn.execute('''SELECT id,role,content,created_at FROM inquiry_demo_posts
        WHERE thread=? AND seq BETWEEN ? AND ? ORDER BY seq''', (thread, first, seq)).fetchall()
    return recent + group, len(group)


def correct_memory(conn, owner, thread, revision, values):
    customer = contact(conn, owner, thread)
    if customer['memory_revision'] != revision:
        raise HTTPException(409, '记忆已更新，请重新查看后再修改。')
    last = conn.execute('SELECT role FROM inquiry_demo_posts WHERE seq=?', (customer['last_seq'],)).fetchone()
    if last['role'] != 'salesperson':
        raise HTTPException(409, '有新询盘待处理，回复后再修改记忆。')
    memory = from_json(customer['memory'], {})
    for key, value in values.items():
        if value and value.strip():
            memory[key] = dict(value=value.strip(), origin='seller', updated_at=now_iso())
        else:
            memory.pop(key, None)
    conn.execute('UPDATE inquiry_demo_customers SET memory=?,memory_revision=memory_revision+1 WHERE thread=? AND owner=?',
                 (to_json(memory), thread, owner))
    return {'memory': memory}


def check_latest(conn, owner, thread, expected):
    customer = contact(conn, owner, thread)
    last = conn.execute('''SELECT p.id,p.role,p.seq,q.status FROM inquiry_demo_posts p
        LEFT JOIN task_queue q ON q.id=p.job_id WHERE p.seq=?''', (customer['last_seq'],)).fetchone()
    if last['id'] != expected or last['role'] != 'customer':
        raise HTTPException(409, '会话已有新消息，请核对最新需求再回复。')
    return last


def post(conn, owner, thread, message_id, content, *, profile=None, expected=None):
    role = 'customer' if profile is not None else 'salesperson'
    if profile is None:
        contact(conn, owner, thread)
    existing = conn.execute('SELECT role,content FROM inquiry_demo_posts WHERE thread=? AND id=?',
                            (thread, message_id)).fetchone()
    if existing:
        if tuple(existing) != (role, content):
            raise HTTPException(409, '消息编号已使用。')
        return {'id': message_id}
    stamp = now_iso()
    if profile is not None:
        conn.execute('''INSERT INTO inquiry_demo_customers(thread,owner,name,company,country,created_at)
            VALUES (?,?,?,?,?,?) ON CONFLICT(thread) DO NOTHING''',
            (thread, owner, profile.name, profile.company, profile.country, stamp))
        contact(conn, owner, thread)
        recent = conn.execute("""SELECT count(*) FROM inquiry_demo_posts WHERE thread=? AND role='customer'
            AND created_at>?""", (thread, datetime.fromtimestamp(time.time()-60, BEIJING_TZ).isoformat(timespec="seconds"))).fetchone()[0]
        if recent >= 60:
            raise HTTPException(429, '发送太快，请稍后再试。')
    else:
        check_latest(conn, owner, thread, expected)
    seq = conn.execute('INSERT INTO inquiry_demo_posts(thread,id,role,content,created_at) VALUES (?,?,?,?,?) RETURNING seq',
                       (thread, message_id, role, content, stamp)).fetchone()[0]
    conn.execute('UPDATE inquiry_demo_customers SET last_seq=? WHERE thread=? AND owner=?', (seq, thread, owner))
    if profile is not None:
        queue_draft(conn, thread, seq)
    return {'id': message_id}


def process_next():
    with get_conn() as conn:
        task = claim_next_task(conn, source=SOURCE, ready_at=clock().isoformat(timespec='microseconds'))
        if not task:
            return False
        conn.commit()
        seq, thread = task['payload']['seq'], task['payload']['thread']
        lease = task['lease_owner']

        def current():
            return conn.execute('''SELECT c.owner,c.memory FROM inquiry_demo_customers c
                JOIN inquiry_demo_posts p ON p.seq=c.last_seq JOIN users u ON u.id=c.owner AND u.enabled=1
                WHERE c.thread=? AND c.last_seq=? AND p.job_id=? AND p.draft IS NULL''',
                (thread, seq, task['id'])).fetchone()

        with task_lease(task):
            row = current()
            if not row:
                complete_task(conn, task['id'], status='skipped', lease_owner=lease)
                return True
            result = None
            error = ''
            try:
                config = get_model_profile_config(conn, 'text')
                if not config.get('apiKey') or not config.get('model'):
                    error = '尚未配置文本模型。可直接人工回复，或配置后重试。'
                else:
                    history, group_size = draft_context(conn, thread, seq, task['payload'].get('first', seq))
                    memory = from_json(row['memory'], {})
                    with chat_slot(conn, row['owner']):
                        result = sales_assistant.compose(conn, history, config, group_size, memory)
            except ChatLimitError as exc:
                conn.rollback()
                if '正在生成' in str(exc) and task['attempt_count'] < task['max_attempts']:
                    retry_task(conn, task['id'], delay_seconds=4, error_message='等待模型空闲', lease_owner=lease)
                    return True
                error = str(exc)
            except Exception:
                conn.rollback()
                error = '本次拟稿失败，可重试或直接人工回复。'
            conn.execute('BEGIN IMMEDIATE')
            if not current():
                status = 'skipped'
            elif error:
                status = 'failed'
            else:
                updates = result.pop('memory_updates', {})
                if updates:
                    for key, fact in updates.items():
                        if fact is None:
                            memory.pop(key, None)
                        else:
                            memory[key] = fact
                    conn.execute('''UPDATE inquiry_demo_customers SET memory=?,memory_revision=memory_revision+1
                        WHERE thread=? AND owner=?''', (to_json(memory), thread, row['owner']))
                conn.execute('UPDATE inquiry_demo_posts SET draft=? WHERE seq=?', (to_json(result), seq))
                status = 'success'
            complete_task(conn, task['id'], status=status, error_message=error, lease_owner=lease)
    return True


def run_worker(stop: threading.Event):
    while not stop.is_set():
        try:
            with get_conn() as conn:
                due = conn.execute('''SELECT 1 FROM task_queue WHERE source=? AND status='pending'
                    AND (run_after IS NULL OR run_after<=?) LIMIT 1''',
                    (SOURCE, clock().isoformat(timespec='microseconds'))).fetchone()
            if due and process_next():
                continue
        except Exception:
            logging.getLogger(__name__).exception('Inquiry worker failed')
        stop.wait(0.5)
