# -*- coding: utf-8 -*-
"""时序数据与日志存储（SQLite，单文件，免安装）。

建表时按 KPC 实验台的六维感知补齐了 soil_temp / co2 / soil_source 三列；
老数据库（没有这三列）启动时自动 ALTER TABLE 迁移，不会丢历史数据。
"""
import json
import os
import sqlite3
import time
import threading

from core.version import SCHEMA_VERSION


SENSOR_COLS = ('ts', 'temp', 'humidity', 'soil_temp', 'soil_moisture', 'light', 'co2',
               'rain', 'rain_forecast', 'valid', 'reason', 'source', 'soil_source')

_PLAN_CN = {'none': '不防治', 'lamp': '杀虫灯', 'spray': '喷药', 'water': '喷水'}


def _plan_cn(key):
    return _PLAN_CN.get(key, key or '--')


class Store:
    def __init__(self, db_path, keep_mqtt=5000, keep_sensor=20000):
        os.makedirs(os.path.dirname(db_path) or '.', exist_ok=True)
        self.path = db_path
        self.keep_mqtt = keep_mqtt
        self.keep_sensor = keep_sensor
        self._lock = threading.Lock()
        self.migration_backup = None
        self._existed = os.path.isfile(db_path) and os.path.getsize(db_path) > 0
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute('PRAGMA journal_mode=WAL')
        self._create()

    def _create(self):
        current = int(self._conn.execute('PRAGMA user_version').fetchone()[0])
        if current > SCHEMA_VERSION:
            self._conn.close()
            raise RuntimeError(
                f'数据库结构版本 v{current} 高于当前程序支持的 v{SCHEMA_VERSION}；'
                '请升级程序，或恢复 data/ 下的备份后再启动。')
        # 老库升级前先做一份在线备份，升级失败可直接回退
        if self._existed and current < SCHEMA_VERSION:
            self._backup_before_migration(current)
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sensor (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    temp REAL, humidity REAL, soil_temp REAL, soil_moisture REAL,
                    light REAL, co2 REAL, rain REAL, rain_forecast REAL,
                    valid INTEGER, reason TEXT, source TEXT, soil_source TEXT
                );
                CREATE TABLE IF NOT EXISTS pest (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    count REAL, count_low REAL, count_high REAL,
                    classes TEXT, source TEXT, area_pct REAL
                );
                CREATE TABLE IF NOT EXISTS mqtt_msg (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    topic TEXT, direction TEXT, qos INTEGER, retain INTEGER,
                    payload TEXT, parsed INTEGER
                );
                CREATE TABLE IF NOT EXISTS decision (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    best TEXT, confidence TEXT, net REAL, reason TEXT,
                    plans TEXT, inputs TEXT,
                    confirmed INTEGER DEFAULT 0, action TEXT, exec_result TEXT
                );
                CREATE TABLE IF NOT EXISTS advice (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    kind TEXT, level TEXT, text TEXT, payload TEXT
                );
                CREATE TABLE IF NOT EXISTS ai_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    kind TEXT, title TEXT,
                    prompt TEXT, response TEXT,
                    status TEXT, meta TEXT
                );
                CREATE TABLE IF NOT EXISTS alarm_ack (
                    id TEXT PRIMARY KEY,
                    action TEXT, note TEXT, operator TEXT, ts TEXT
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    ip TEXT, method TEXT, path TEXT, status INTEGER,
                    operator TEXT, role TEXT, duration_ms REAL, note TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_sensor_ts ON sensor(ts);
                CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
                CREATE INDEX IF NOT EXISTS idx_mqtt_ts ON mqtt_msg(ts);
                CREATE INDEX IF NOT EXISTS idx_decision_ts ON decision(ts);
                """
            )
            # 老库迁移：缺列就补上
            self._ensure_columns('sensor', {
                'soil_temp': 'REAL', 'co2': 'REAL', 'soil_source': 'TEXT',
            })
            self._ensure_columns('pest', {'area_pct': 'REAL'})
            if current < SCHEMA_VERSION:
                self._conn.execute(f'PRAGMA user_version={SCHEMA_VERSION}')

    def _backup_before_migration(self, current):
        """升级前用 sqlite backup API 留一份完整副本（含 WAL 中的数据）。"""
        bak = f'{self.path}.bak-v{current}-{time.strftime("%Y%m%d-%H%M%S")}'
        if os.path.exists(bak):
            return bak
        try:
            dst = sqlite3.connect(bak)
            try:
                with dst:
                    self._conn.backup(dst)
            finally:
                dst.close()
        except sqlite3.Error:
            return None
        self.migration_backup = bak
        return bak

    def schema_version(self):
        with self._lock:
            return int(self._conn.execute('PRAGMA user_version').fetchone()[0])

    def _ensure_columns(self, table, spec):
        have = {r[1] for r in self._conn.execute('PRAGMA table_info("%s")' % table)}
        for col, typ in spec.items():
            if col not in have:
                try:
                    self._conn.execute('ALTER TABLE "%s" ADD COLUMN %s %s' % (table, col, typ))
                except sqlite3.OperationalError:
                    pass

    # ---------- 写入 ----------
    def add_sensor(self, rec):
        sql = ("INSERT INTO sensor(ts,temp,humidity,soil_temp,soil_moisture,light,co2,"
               "rain,rain_forecast,valid,reason,source,soil_source) "
               "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)")
        with self._lock, self._conn:
            self._conn.execute(sql, (
                rec.get('ts'), rec.get('temp'), rec.get('humidity'), rec.get('soil_temp'),
                rec.get('soil_moisture'), rec.get('light'), rec.get('co2'),
                rec.get('rain'), rec.get('rain_forecast'),
                1 if rec.get('valid') else 0, rec.get('reason', ''),
                rec.get('source', 'mqtt'), rec.get('soil_source')))

    def add_pest(self, rec):
        sql = ("INSERT INTO pest(ts,count,count_low,count_high,classes,source,area_pct) "
               "VALUES(?,?,?,?,?,?,?)")
        with self._lock, self._conn:
            self._conn.execute(sql, (
                rec.get('ts'), rec.get('count'), rec.get('count_low'), rec.get('count_high'),
                json.dumps(rec.get('classes', {}), ensure_ascii=False), rec.get('source', 'vision'),
                rec.get('area_pct')))

    def add_mqtt(self, rec):
        sql = ("INSERT INTO mqtt_msg(ts,topic,direction,qos,retain,payload,parsed) "
               "VALUES(?,?,?,?,?,?,?)")
        with self._lock, self._conn:
            self._conn.execute(sql, (
                rec.get('ts'), rec.get('topic'), rec.get('direction', 'in'), rec.get('qos', 0),
                int(rec.get('retain') or 0), rec.get('payload', ''), 1 if rec.get('parsed') else 0))

    def add_decision(self, rec):
        sql = ("INSERT INTO decision(ts,best,confidence,net,reason,plans,inputs,confirmed,action,exec_result) "
               "VALUES(?,?,?,?,?,?,?,?,?,?)")
        with self._lock, self._conn:
            cur = self._conn.execute(sql, (
                rec.get('ts'), rec.get('best'), rec.get('confidence'), rec.get('net'),
                rec.get('reason'), json.dumps(rec.get('plans', []), ensure_ascii=False),
                json.dumps(rec.get('inputs', {}), ensure_ascii=False),
                1 if rec.get('confirmed') else 0, rec.get('action'), rec.get('exec_result')))
            return cur.lastrowid

    def mark_decision(self, decision_id, action, exec_result):
        with self._lock, self._conn:
            self._conn.execute('UPDATE decision SET confirmed=1, action=?, exec_result=? WHERE id=?',
                               (action, exec_result, decision_id))

    def add_advice(self, rec):
        with self._lock, self._conn:
            self._conn.execute('INSERT INTO advice(ts,kind,level,text,payload) VALUES(?,?,?,?,?)',
                               (rec.get('ts'), rec.get('kind'), rec.get('level'),
                                rec.get('text'), json.dumps(rec.get('payload', {}), ensure_ascii=False)))

    def add_ai_log(self, rec):
        """AI 分析 / 处方 / 审批留痕。response 截 8KB，prompt 截 4KB，防日志膨胀。"""
        with self._lock, self._conn:
            self._conn.execute(
                'INSERT INTO ai_log(ts,kind,title,prompt,response,status,meta) VALUES(?,?,?,?,?,?,?)',
                (rec.get('ts'), rec.get('kind'), rec.get('title'),
                 str(rec.get('prompt') or '')[:4000], str(rec.get('response') or '')[:8000],
                 rec.get('status'), json.dumps(rec.get('meta', {}), ensure_ascii=False)))

    def recent_ai(self, limit=30):
        cols = ['ts', 'kind', 'title', 'response', 'status', 'meta']
        rows = self._query('SELECT %s FROM ai_log ORDER BY id DESC LIMIT ?' % ','.join(cols), (limit,))
        out = []
        for r in rows:
            d = dict(zip(cols, r))
            try:
                d['meta'] = json.loads(d['meta'] or '{}')
            except Exception:
                d['meta'] = {}
            out.append(d)
        return out

    def ai_log_detail(self, log_id):
        rows = self._query(
            'SELECT id, ts, kind, title, prompt, response, status, meta FROM ai_log WHERE id = ?',
            (int(log_id),))
        if not rows:
            return None
        r = rows[0]
        d = dict(zip(['id', 'ts', 'kind', 'title', 'prompt', 'response', 'status', 'meta'], r))
        try:
            d['meta'] = json.loads(d['meta'] or '{}')
        except Exception:
            d['meta'] = {}
        return d

    def ai_logs_page(self, page=1, size=20):
        """列表只要摘要：不返回 prompt 与完整 response（单条可达数 KB）。"""
        page = max(1, int(page or 1)); size = max(1, min(100, int(size or 20)))
        rows = self._query(
            'SELECT id, ts, kind, title, response, status FROM ai_log ORDER BY id DESC LIMIT ? OFFSET ?',
            (size, (page - 1) * size))
        items = []
        for r in rows:
            d = dict(zip(['id', 'ts', 'kind', 'title', 'response', 'status'], r))
            txt = str(d.pop('response') or '')
            d['summary'] = txt[:80].replace('\n', ' ')
            d['len'] = len(txt)
            items.append(d)
        total = self._query('SELECT COUNT(*) FROM ai_log')[0][0]
        return {'items': items, 'page': page, 'size': size, 'total': total}

    # ---------- 查询 ----------
    def recent_sensor(self, limit=120):
        cols = list(SENSOR_COLS)
        rows = self._query('SELECT %s FROM sensor ORDER BY id DESC LIMIT ?' % ','.join(cols), (limit,))
        return [dict(zip(cols, r)) for r in reversed(rows)]

    def recent_pest(self, limit=60):
        cols = ['ts', 'count', 'count_low', 'count_high', 'area_pct', 'classes', 'source']
        rows = self._query('SELECT %s FROM pest ORDER BY id DESC LIMIT ?' % ','.join(cols), (limit,))
        out = []
        for r in reversed(rows):
            d = dict(zip(cols, r))
            try:
                d['classes'] = json.loads(d['classes'] or '{}')
            except Exception:
                d['classes'] = {}
            out.append(d)
        return out

    def recent_mqtt(self, limit=40):
        cols = ['ts', 'topic', 'direction', 'qos', 'retain', 'payload', 'parsed']
        rows = self._query('SELECT %s FROM mqtt_msg ORDER BY id DESC LIMIT ?' % ','.join(cols), (limit,))
        return [dict(zip(cols, r)) for r in rows]

    def recent_decisions(self, limit=20):
        cols = ['ts', 'best', 'confidence', 'net', 'reason', 'plans', 'confirmed', 'action', 'exec_result']
        rows = self._query('SELECT %s FROM decision ORDER BY id DESC LIMIT ?' % ','.join(cols), (limit,))
        out = []
        for r in rows:
            d = dict(zip(cols, r))
            try:
                d['plans'] = json.loads(d['plans'] or '[]')
            except Exception:
                d['plans'] = []
            out.append(d)
        return out

    def recent_advice(self, limit=12):
        cols = ['ts', 'kind', 'level', 'text']
        rows = self._query('SELECT %s FROM advice ORDER BY id DESC LIMIT ?' % ','.join(cols), (limit,))
        return [dict(zip(cols, r)) for r in rows]

    def recent_timeline(self, limit=80):
        """统一留痕：决策记录 + AI 留痕 + 农事建议，按时间倒序合成一条故事线。

        原来「决策留痕」和「AI 留痕」是两张表两个视图，答辩时讲不清
        「感知 → 决策 → AI → 审批 → 执行」的先后关系；这里给一份合并视图。
        """
        n = max(10, int(limit))
        ai_stage = {'rx': 'AI 处方', 'review': 'AI 审批', 'approve': '人工审批',
                    'market': '行情分析', 'analyze': '自由分析', 'test': '接口测试'}
        items = []
        for r in self.recent_decisions(n):
            items.append({
                'ts': r.get('ts'), 'group': 'decision', 'stage': '规则决策',
                'title': '最优方案：%s' % _plan_cn(r.get('best')),
                'detail': (r.get('reason') or '')[:240],
                'status': '已下发' if r.get('confirmed') else '观察',
                'ok': bool(r.get('confirmed')),
                'meta': {'best': r.get('best'), 'net': r.get('net'),
                         'confidence': r.get('confidence')},
            })
        for r in self.recent_ai(n):
            resp = str(r.get('response') or '')
            try:
                meta = json.loads(resp) if resp.strip().startswith('{') else {}
            except ValueError:
                meta = {}
            detail = (meta.get('summary') or meta.get('msg') or resp)[:240]
            if r.get('kind') == 'approve' and isinstance(meta, dict) and 'approved' in meta:
                detail = ('已批准' if meta.get('approved') else '已驳回')
                if meta.get('reviewer'):
                    detail += '（%s）' % meta['reviewer']
                if meta.get('note'):
                    detail += '：%s' % meta['note']
            items.append({
                'ts': r.get('ts'), 'group': 'ai',
                'stage': ai_stage.get(r.get('kind'), 'AI'),
                'title': r.get('title') or 'AI 记录',
                'detail': detail,
                'status': {'ok': '通过', 'error': '失败', 'rejected': '驳回'}.get(
                    r.get('status'), r.get('status') or ''),
                'ok': r.get('status') == 'ok',
                'meta': {'kind': r.get('kind'), 'meta': r.get('meta') or {}},
            })
        for r in self.recent_advice(max(6, n // 3)):
            items.append({
                'ts': r.get('ts'), 'group': 'advice', 'stage': '农事建议',
                'title': {'irrigation': '灌溉建议', 'fertilizer': '施肥建议'}.get(
                    r.get('kind'), '农事建议'),
                'detail': (r.get('text') or '')[:240],
                'status': {'warn': '需处理', 'info': '提示'}.get(r.get('level'), r.get('level') or ''),
                'ok': r.get('level') != 'warn',
                'meta': {'kind': r.get('kind'), 'level': r.get('level')},
            })
        items.sort(key=lambda x: str(x.get('ts') or ''), reverse=True)
        # 农事建议每 3 秒生成一次，内容高度重复；同一标题只保留最新一条，
        # 避免统一时间线被“灌溉/施肥/光照”刷屏（决策、AI、审批仍全部保留）。
        seen_advice, merged = set(), []
        for it in items:
            if it.get('group') == 'advice':
                key = (it.get('title') or '', it.get('status') or '')
                if key in seen_advice:
                    continue
                seen_advice.add(key)
            merged.append(it)
        return merged[:n]

    def count_sprays(self, hours=None):
        sql = "SELECT COUNT(*) FROM decision WHERE confirmed=1 AND action='spray_on'"
        args = ()
        if hours:
            sql += " AND ts >= datetime('now','localtime','-%d hours')" % int(hours)
        return self._query(sql, args)[0][0]

    def last_spray_ts(self):
        rows = self._query("SELECT ts FROM decision WHERE confirmed=1 AND action='spray_on' "
                           "ORDER BY id DESC LIMIT 1")
        return rows[0][0] if rows else None

    # ---------- 2026-11-17：增量日志 / 历史降采样（给前端减轻首屏负担） ----------
    def logs_page(self, after_id=0, limit=30):
        """按自增 id 取增量报文 + 最近决策，供 SSE 之外的轮询路径使用。"""
        rows = self._query(
            'SELECT id, ts, topic, direction, payload FROM mqtt_msg '
            'WHERE id > ? ORDER BY id ASC LIMIT ?', (int(after_id or 0), int(limit or 30)))
        mqtt = []
        for r in rows:
            body = str(r[4] or '')
            mqtt.append({'id': r[0], 'ts': r[1], 'topic': r[2], 'direction': r[3],
                         'payload': body[:240], 'truncated': len(body) > 240})
            # 列表只回前 240 字符：单条报文常见 1~2KB，30 条就是 40KB+

        next_id = mqtt[-1]['id'] if mqtt else int(after_id or 0)
        # 决策只回列表需要的 5 个字段：plans/inputs 让单条从 ~1.7KB 降到 ~120B
        dec = []
        for d in self.recent_decisions(12):
            dec.append({'ts': d.get('ts'), 'best': d.get('best'), 'net': d.get('net'),
                        'confidence': d.get('confidence'), 'reason': d.get('reason'),
                        'confirmed': d.get('confirmed'), 'action': d.get('action'),
                        'exec_result': d.get('exec_result')})
        return {'mqtt': mqtt, 'decisions': dec, 'next': next_id}

    def sensor_buckets(self, minutes=120, bucket_s=60, max_points=240):
        """把 sensor 表按时间桶聚合成少量点（长周期画图不再拉原始帧）。"""
        try:
            minutes = max(1, min(24 * 60, int(minutes)))
            bucket_s = max(10, min(3600, int(bucket_s)))
        except (TypeError, ValueError):
            minutes, bucket_s = 120, 60
        limit = max(60, min(20000, int(minutes * 60 / max(1, bucket_s)) * 4))
        rows = self.recent_sensor(limit)
        if not rows:
            return []
        buckets = {}
        for r in rows:
            ts = r.get('ts') or ''
            try:
                epoch = time.mktime(time.strptime(ts, '%Y-%m-%d %H:%M:%S'))
            except (TypeError, ValueError):
                continue
            key = int(epoch // bucket_s)
            b = buckets.setdefault(key, {'n': 0, 'temp': 0.0, 'humidity': 0.0,
                                         'soil_moisture': 0.0, 'light': 0.0, 'co2': 0.0})
            b['n'] += 1
            for f in ('temp', 'humidity', 'soil_moisture', 'light', 'co2'):
                v = r.get(f)
                if isinstance(v, (int, float)):
                    b[f] += float(v)
        out = []
        for key in sorted(buckets)[-max_points:]:
            b = buckets[key]
            n = b['n'] or 1
            out.append({'ts': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(key * bucket_s)),
                        'temp': round(b['temp'] / n, 1), 'humidity': round(b['humidity'] / n, 1),
                        'soil_moisture': round(b['soil_moisture'] / n, 1),
                        'light': round(b['light'] / n, 0), 'co2': round(b['co2'] / n, 0)})
        return out

    def mqtt_count(self):
        return self._query('SELECT COUNT(*) FROM mqtt_msg')[0][0]

    def reset_decisions(self):
        with self._lock, self._conn:
            self._conn.execute('DELETE FROM decision')

    # ---------- 告警处置（2026-11-17）：只存处置结果，条目本身每次现算 ----------
    def alarm_ack_map(self):
        rows = self._query('SELECT id, action, note, operator, ts FROM alarm_ack')
        return {r[0]: {'action': r[1], 'note': r[2], 'operator': r[3], 'ts': r[4]}
                for r in rows}

    def alarm_ack_set(self, alarm_id, action, note='', operator='现场操作员'):
        """action: ack（确认真实）/ false（误报）/ order（派单）/ reopen（撤销处置）"""
        now = time.strftime('%Y-%m-%d %H:%M:%S')
        with self._lock, self._conn:
            if action == 'reopen':
                self._conn.execute('DELETE FROM alarm_ack WHERE id = ?', (alarm_id,))
                return True
            self._conn.execute(
                'INSERT INTO alarm_ack(id, action, note, operator, ts) VALUES(?,?,?,?,?) '
                'ON CONFLICT(id) DO UPDATE SET action=excluded.action, note=excluded.note, '
                'operator=excluded.operator, ts=excluded.ts',
                (alarm_id, action, str(note or '')[:400], str(operator or '')[:40], now))
        return True

    def _query(self, sql, args=()):
        with self._lock:
            cur = self._conn.execute(sql, args)
            return cur.fetchall()

    # ---------- 操作审计 ----------
    def add_audit(self, rec):
        sql = ("INSERT INTO audit_log(ts,ip,method,path,status,operator,role,duration_ms,note) "
               "VALUES(?,?,?,?,?,?,?,?,?)")
        with self._lock, self._conn:
            self._conn.execute(sql, (
                rec.get('ts'), rec.get('ip'), rec.get('method'), rec.get('path'),
                rec.get('status'), rec.get('operator'), rec.get('role'),
                rec.get('duration_ms'), rec.get('note', '')))

    def audit(self, limit=100):
        rows = self._query(
            "SELECT ts,ip,method,path,status,operator,role,duration_ms,note "
            "FROM audit_log ORDER BY id DESC LIMIT ?", (int(limit),))
        cols = ('ts', 'ip', 'method', 'path', 'status', 'operator', 'role', 'duration_ms', 'note')
        return [dict(zip(cols, r)) for r in rows]

    def audit_count(self):
        return int(self._query("SELECT COUNT(*) FROM audit_log")[0][0])

    # ---------- 清理 ----------
    def trim(self):
        with self._lock, self._conn:
            self._conn.execute('DELETE FROM mqtt_msg WHERE id NOT IN '
                               '(SELECT id FROM mqtt_msg ORDER BY id DESC LIMIT ?)', (self.keep_mqtt,))
            self._conn.execute('DELETE FROM sensor WHERE id NOT IN '
                               '(SELECT id FROM sensor ORDER BY id DESC LIMIT ?)', (self.keep_sensor,))
            # ai_log / advice 同步设上限，防止长期运行无限膨胀
            self._conn.execute('DELETE FROM ai_log WHERE id NOT IN '
                               '(SELECT id FROM ai_log ORDER BY id DESC LIMIT 500)')
            self._conn.execute('DELETE FROM advice WHERE id NOT IN '
                               '(SELECT id FROM advice ORDER BY id DESC LIMIT 500)')
            # 视觉结果与决策记录也会长期累积（pest 每帧一条、decision 每次变化一条）
            self._conn.execute('DELETE FROM pest WHERE id NOT IN '
                               '(SELECT id FROM pest ORDER BY id DESC LIMIT 3000)')
            self._conn.execute('DELETE FROM decision WHERE id NOT IN '
                               '(SELECT id FROM decision ORDER BY id DESC LIMIT 2000)')
            self._conn.execute('DELETE FROM audit_log WHERE id NOT IN '
                               '(SELECT id FROM audit_log ORDER BY id DESC LIMIT 5000)')

    def close(self):
        """关闭前 checkpoint，避免把 WAL 留在磁盘上（强杀会丢最近数据）。"""
        with self._lock:
            try:
                self._conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            except sqlite3.Error:
                pass
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
