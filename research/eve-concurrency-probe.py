"""Prueba del protocolo local de eve. No requiere el intérprete. Python 3.10+."""
import multiprocessing as mp
import sqlite3
import tempfile
from pathlib import Path

def connect(path):
    return sqlite3.connect(path, timeout=10)

def apply(path, session, base, op, payload, fail=False):
    db = connect(path)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            receipt = db.execute("SELECT base, payload, revision FROM receipts WHERE session=? AND op=?", (session, op)).fetchone()
            if receipt:
                return ('replay', receipt[2]) if receipt[:2] == (base, payload) else ('mismatch', None)
            changed = db.execute("UPDATE heads SET rev=rev+1 WHERE session=? AND rev=?", (session, base))
            if changed.rowcount != 1:
                return ('conflict', None)
            db.execute("INSERT INTO receipts VALUES(?,?,?,?,?)", (session, op, base, payload, base+1))
            if fail:
                raise RuntimeError("interrupción antes de confirmar")
            return ('ok',base+1)
    finally:
        db.close()

def writer(path, gate, q, session, op):
    gate.wait(20)
    q.put(apply(path, session, 0, op, 'edit-' + op))

def race(path, jobs):
    gate, q = mp.Barrier(len(jobs)), mp.Queue()
    ps = [mp.Process(target=writer, args=(path, gate, q, s, op)) for s,op in jobs]
    for p in ps:
        p.start()
    results = [q.get(timeout=30)[0] for p in ps]
    for p in ps:
        p.join(20)
        assert p.exitcode == 0
    return results

def run(path):
    db = connect(path)
    db.executescript("""
    CREATE TABLE heads(session TEXT PRIMARY KEY, rev INTEGER);
    CREATE TABLE receipts(session TEXT, op TEXT, base INTEGER, payload TEXT, revision INTEGER, PRIMARY KEY(session, op));
    """)
    sessions = ['same','retry','fail','stale'] + [str(i) for i in range(8)]
    db.executemany("INSERT INTO heads VALUES(?,0)", [(s,) for s in sessions])
    db.commit()
    db.close()
    r = race(path, [('same',str(i)) for i in range(8)])
    assert r.count('ok') == 1 and r.count('conflict') == 7
    r = race(path, [('retry','p')]*8)
    assert r.count('ok') == 1 and r.count('replay') == 7
    r = race(path, [(str(i),'p') for i in range(8)])
    assert r.count('ok') == 8
    assert apply(path,'retry',0,'p','other')[0] == 'mismatch'
    assert apply(path,'retry',1,'new','second') == ('ok',2)
    assert apply(path,'retry',0,'p','edit-p') == ('replay',1)
    try:
        apply(path,'fail',0,'x','edit',True)
    except RuntimeError:
        pass
    assert apply(path,'fail',0,'x','edit') == ('ok',1)
    assert apply(path,'stale',0,'a','change') == ('ok',1)
    assert apply(path,'stale',1,'b','undo') == ('ok',2)
    assert apply(path,'stale',0,'c','old')[0] == 'conflict'
    with connect(path) as db:
        assert db.execute('SELECT count(*) FROM receipts').fetchone()[0] == 14
        assert db.execute('SELECT sum(rev) FROM heads').fetchone()[0] == 14
    db.close()

if __name__ == '__main__':
    for i in range(10):
        with tempfile.TemporaryDirectory() as root:
            run(str(Path(root)/'probe.db'))
    print('10 rondas OK. Por ronda: 1+7 conflictos, 1+7 repeticiones, 8 sesiones independientes.')
