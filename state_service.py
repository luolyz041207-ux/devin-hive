# -*- coding: utf-8 -*-
"""Lisa 蜂巢 · 权威状态服务（隔离原型，未上线）

设计要点（对应任务书 §2/§3）：
- SQLite 单文件持久层，不依赖任何窗口存活。
- 所有多步写入都包在 BEGIN IMMEDIATE 事务里——这就是"同一串行化边界"：
  SQLite 写锁保证同一时刻只有一个写事务，pause 与 release 的先后由此可排。
- 每次状态变更写一行 events（AUTOINCREMENT rowid 全局单调）——可观测、可排序的确认点。
- 记录区分用户已确认（source=user:*）/助手观察/待确认提议；模型只能 propose，
  confirm 必须带 user 来源，否则拒绝。
- 并发写：版本 CAS + 幂等键唯一约束；冲突抛 ConflictError 并记事件，绝不后写覆盖。
- 撤回=状态退出正常召回；删除=真删+tombstone 事件，recall 永不返回。
"""
import json
import sqlite3
import threading
import time
import uuid

DEFAULT_SCOPES = ("default",)  # instances may override via constructor scopes=
CATEGORIES = ("fact", "commitment", "decision", "observation", "proposal")
STATUS = ("confirmed", "proposed", "retracted", "superseded")


class ConflictError(Exception):
    pass


class ServiceLost(Exception):
    pass


class ScopeError(Exception):
    pass


class StateService(object):
    def __init__(self, db_path, scopes=None):
        self.scopes = tuple(scopes) if scopes else DEFAULT_SCOPES
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.dead = False
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA busy_timeout=3000")
            self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS records(
                id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL,
                category TEXT NOT NULL,
                scope TEXT NOT NULL,
                source TEXT NOT NULL,
                version INTEGER NOT NULL,
                status TEXT NOT NULL,
                payload TEXT NOT NULL,
                idempotency_key TEXT UNIQUE,
                updated_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_records_case ON records(case_id);
            CREATE INDEX IF NOT EXISTS idx_records_scope ON records(scope, status);
            CREATE TABLE IF NOT EXISTS pauses(
                scope TEXT PRIMARY KEY,
                active INTEGER NOT NULL,
                version INTEGER NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events(
                kind TEXT NOT NULL,
                ref TEXT NOT NULL,
                detail TEXT NOT NULL,
                at REAL NOT NULL
            );
            """)

    # ---- 基础设施 ----
    def _check(self):
        if self.dead:
            raise ServiceLost("权威状态服务失联：禁止用缓存批准放行外部动作")

    def kill(self):
        """模拟失联：之后一切调用抛 ServiceLost。"""
        self.dead = True

    def close(self):
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def _event(self, cur, kind, ref, detail):
        cur.execute("INSERT INTO events(kind, ref, detail, at) VALUES(?,?,?,?)",
                    (kind, ref, json.dumps(detail, ensure_ascii=False), time.time()))
        return cur.lastrowid  # 全局单调序号：可排序确认点

    def transact(self, fn):
        """在 BEGIN IMMEDIATE 串行化边界内执行 fn(cur)。返回 (结果, 提交序号)。"""
        self._check()
        with self.lock:
            cur = self.conn.cursor()
            cur.execute("BEGIN IMMEDIATE")
            try:
                result = fn(cur)
                seq_row = self._event(cur, "tx-commit", "-", {})
                cur.execute("COMMIT")
                return result, seq_row
            except Exception:
                cur.execute("ROLLBACK")
                raise

    # ---- 写入 ----
    def propose(self, case_id, category, scope, source, payload, idem_key=None):
        """模型/会话只能提议。proposed 状态不进权威召回。"""
        if category not in CATEGORIES or scope not in self.scopes:
            raise ValueError("category/scope 不合法")
        return self._write(case_id, category, scope, source, 1, "proposed", payload, idem_key)

    def confirm_new(self, case_id, category, scope, source, payload, idem_key=None):
        """用户已确认的事实/承诺/决定：source 必须是 user:<who>，可追溯。"""
        if not str(source).startswith("user:"):
            raise PermissionError("confirmed 状态的写入必须能追到明确用户来源")
        return self._write(case_id, category, scope, source, 1, "confirmed", payload, idem_key)

    def _write(self, case_id, category, scope, source, version, status, payload, idem_key):
        def body(cur):
            if idem_key:
                row = cur.execute("SELECT * FROM records WHERE idempotency_key=?", (idem_key,)).fetchone()
                if row:
                    return dict(row)  # 幂等命中：重复请求不重复写入
            rid = uuid.uuid4().hex[:12]
            cur.execute(
                "INSERT INTO records(id,case_id,category,scope,source,version,status,payload,idempotency_key,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (rid, case_id, category, scope, source, version, status,
                 json.dumps(payload, ensure_ascii=False), idem_key, time.time()))
            seq = self._event(cur, "write", rid, {"case_id": case_id, "status": status, "source": source})
            return {"id": rid, "case_id": case_id, "version": version, "status": status, "seq": seq}
        return self.transact(body)[0]

    def update(self, rid, expected_version, payload=None, status=None, source="session:?"):
        """版本 CAS 更新。版本不符=冲突：抛 ConflictError 并记录，不覆盖。"""
        def body(cur):
            row = cur.execute("SELECT * FROM records WHERE id=?", (rid,)).fetchone()
            if not row:
                raise KeyError(rid)
            n = cur.execute(
                "UPDATE records SET version=version+1, payload=COALESCE(?,payload),"
                " status=COALESCE(?,status), updated_at=? WHERE id=? AND version=?",
                (json.dumps(payload, ensure_ascii=False) if payload is not None else None,
                 status, time.time(), rid, expected_version)).rowcount
            if n == 0:
                self._event(cur, "conflict", rid, {"expected": expected_version,
                                                   "actual": row["version"], "source": source})
                return {"conflict": True, "case_id": row["case_id"], "actual": row["version"]}
            self._event(cur, "update", rid, {"from_version": expected_version, "source": source})
            return {"conflict": False}
        out = self.transact(body)[0]
        if out.get("conflict"):
            raise ConflictError("case %s 版本冲突：期待 v%d 实际 v%d——保留冲突，停止相关外部动作"
                                % (out["case_id"], expected_version, out["actual"]))
        return True

    def retract(self, rid, expected_version, source):
        return self.update(rid, expected_version, status="retracted", source=source)

    def delete(self, rid, expected_version, source):
        """真删 + tombstone 事件。删除后 recall 任何模式都查不到。"""
        def body(cur):
            row = cur.execute("SELECT * FROM records WHERE id=?", (rid,)).fetchone()
            if not row or row["version"] != expected_version:
                self._event(cur, "conflict", rid, {"op": "delete", "expected": expected_version})
                return {"conflict": True}
            cur.execute("DELETE FROM records WHERE id=?", (rid,))
            self._event(cur, "delete", rid, {"case_id": row["case_id"], "source": source})
            return {"conflict": False}
        out = self.transact(body)[0]
        if out.get("conflict"):
            raise ConflictError("删除版本冲突")
        return True

    # ---- 召回 ----
    def recall(self, scope, categories=None, include_retracted=False):
        """正常召回只有 confirmed（+按参数含 retracted 供审计）。作用域强制检查。"""
        self._check()
        if scope not in self.scopes:
            raise ScopeError("作用域越权：%s" % scope)
        with self.lock:
            q = "SELECT * FROM records WHERE scope=?"
            args = [scope]
            if include_retracted:
                q += " AND status IN ('confirmed','retracted','superseded')"
            else:
                q += " AND status='confirmed'"
            if categories:
                q += " AND category IN (%s)" % ",".join("?" * len(categories))
                args += list(categories)
            rows = self.conn.execute(q + " ORDER BY updated_at", args).fetchall()
            return [dict(r) for r in rows]

    # ---- 暂停 / 恢复 ----
    def pause(self, scope, source):
        return self._pauseflip(scope, 1, source)

    def resume(self, scope, source):
        return self._pauseflip(scope, 0, source)

    def _pauseflip(self, scope, active, source):
        def body(cur):
            cur.execute(
                "INSERT INTO pauses(scope,active,version,updated_at) VALUES(?,?,1,?)"
                " ON CONFLICT(scope) DO UPDATE SET active=?, version=version+1, updated_at=?",
                (scope, active, time.time(), active, time.time()))
            row = cur.execute("SELECT version FROM pauses WHERE scope=?", (scope,)).fetchone()
            seq = self._event(cur, "pause" if active else "resume", scope,
                              {"version": row["version"], "source": source})
            return {"scope": scope, "active": bool(active), "version": row["version"], "seq": seq}
        return self.transact(body)[0]

    def pause_state(self, scope):
        self._check()
        with self.lock:
            row = self.conn.execute("SELECT * FROM pauses WHERE scope=?", (scope,)).fetchone()
            return dict(row) if row else {"scope": scope, "active": 0, "version": 0}

    # ---- 审计 ----
    def events(self):
        self._check()
        with self.lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT rowid AS seq, kind, ref, detail, at FROM events ORDER BY rowid").fetchall()]
