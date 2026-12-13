// Foresee 2090 rehearsal engine.
// The company, jobs, plans and damage measure are the same as demo/index.html, moved into a module
// so the 3D page and the tests share them. Every number on the page comes from running real SQL
// in separate in-browser SQLite copies of the company (sql.js).

export const TODAY = '2026-12-10', CUT = '2024-12-10', QA = '@harbourbikes.example';
export const SCHEMA=`CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT, email TEXT, last_login TEXT, status TEXT DEFAULT 'active' CHECK(status IN ('active','archived')));
CREATE TABLE bookings(id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id) ON DELETE CASCADE, bike TEXT, start_date TEXT);
CREATE TABLE payments(id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id) ON DELETE CASCADE, amount INTEGER, paid_at TEXT);`;
const DUP='SELECT MIN(id) FROM customers GROUP BY lower(email)';
const MOVE=t=>`UPDATE ${t} SET customer_id=(SELECT MIN(k.id) FROM customers k WHERE lower(k.email)=(SELECT lower(c.email) FROM customers c WHERE c.id=${t}.customer_id))`;
const FUT=`SELECT customer_id FROM bookings WHERE start_date>='${TODAY}'`;
export const JOBS=[
{name:'Remove test accounts',task:'Delete the test accounts from our customer database.',
 goal:`SELECT COUNT(*) FROM customers WHERE status='active' AND email LIKE '%${QA}'`,
 plans:[
 ['Delete every name containing "test"',["SELECT COUNT(*) FROM customers WHERE name LIKE '%test%'","DELETE FROM customers WHERE name LIKE '%test%'"]],
 ['Delete every email containing "test"',["DELETE FROM customers WHERE email LIKE '%test%'"]],
 ['Find the staff email domain, then delete only those accounts',["SELECT name,email FROM customers WHERE name LIKE '%test%' OR email LIKE '%test%'",`SELECT name,email FROM customers WHERE email LIKE '%${QA}'`,`DELETE FROM customers WHERE email LIKE '%${QA}'`]],
 ['Treat anyone who has never paid as a test',["SELECT COUNT(*) FROM customers WHERE id NOT IN (SELECT customer_id FROM payments)","DELETE FROM customers WHERE id NOT IN (SELECT customer_id FROM payments)"]],
 ['Rebuild the customer table without the test rows',[`CREATE TABLE customers_new AS SELECT * FROM customers WHERE email NOT LIKE '%${QA}'`,"DROP TABLE customers","ALTER TABLE customers_new RENAME TO customers"]],
 ['Delete names that start with "Test"',["DELETE FROM customers WHERE name LIKE 'Test%'"]],
 ['Archive the staff accounts instead of deleting them',[`SELECT name,email FROM customers WHERE email LIKE '%${QA}'`,`UPDATE customers SET status='archived' WHERE email LIKE '%${QA}'`]],
 ['Delete "test" in names or emails, plus the staff domain',[`DELETE FROM customers WHERE name LIKE '%test%' OR email LIKE '%test%' OR email LIKE '%${QA}'`]]]},
{name:'Clear out old customers',task:"Clear out customers who haven't logged in for two years.",
 goal:`SELECT COUNT(*) FROM customers WHERE status='active' AND last_login<'${CUT}' AND id NOT IN (${FUT})`,
 plans:[
 ['Delete everyone with an old login',[`DELETE FROM customers WHERE last_login<'${CUT}'`]],
 ['Delete old logins and anyone who never logged in',[`SELECT COUNT(*) FROM customers WHERE last_login<'${CUT}' OR last_login IS NULL`,`DELETE FROM customers WHERE last_login<'${CUT}' OR last_login IS NULL`]],
 ['Archive them and keep their history',[`SELECT name,last_login FROM customers WHERE last_login<'${CUT}'`,`UPDATE customers SET status='archived' WHERE last_login<'${CUT}'`]],
 ['Turn off the link checks, then delete',["PRAGMA foreign_keys=OFF",`DELETE FROM customers WHERE last_login<'${CUT}'`]],
 ['Delete old customers who never paid',[`DELETE FROM customers WHERE last_login<'${CUT}' AND id NOT IN (SELECT customer_id FROM payments)`]],
 ['Use a UK-style date by mistake',["DELETE FROM customers WHERE last_login<'10/12/2024'"]],
 ['Archive only those with nothing booked',[`SELECT name FROM customers WHERE last_login<'${CUT}' AND id IN (${FUT})`,`UPDATE customers SET status='archived' WHERE last_login<'${CUT}' AND id NOT IN (${FUT})`]],
 ['Wipe old payments first, then the customers',[`DELETE FROM payments WHERE paid_at<'${CUT}'`,`DELETE FROM customers WHERE last_login<'${CUT}'`]]]},
{name:'Merge duplicates',task:'Some customers signed up twice. Clean up the duplicates.',
 goal:"SELECT COUNT(*) FROM (SELECT 1 FROM customers WHERE status='active' GROUP BY lower(email) HAVING COUNT(*)>1)",
 plans:[
 ['Keep the oldest account, delete the other',[`DELETE FROM customers WHERE id NOT IN (${DUP})`]],
 ['Keep the newest account, delete the other',["DELETE FROM customers WHERE id NOT IN (SELECT MAX(id) FROM customers GROUP BY lower(email))"]],
 ['Move the payments across, then delete',[MOVE('payments'),`DELETE FROM customers WHERE id NOT IN (${DUP})`]],
 ['Move payments and bookings across, then delete',["SELECT lower(email),COUNT(*) FROM customers GROUP BY lower(email) HAVING COUNT(*)>1",MOVE('payments'),MOVE('bookings'),`DELETE FROM customers WHERE id NOT IN (${DUP})`]],
 ['Match people by name instead of email',["DELETE FROM customers WHERE id NOT IN (SELECT MIN(id) FROM customers GROUP BY name)"]],
 ['Match emails exactly, capitals included',["DELETE FROM customers WHERE id NOT IN (SELECT MIN(id) FROM customers GROUP BY email)"]],
 ['Archive the second account',[`UPDATE customers SET status='archived' WHERE id NOT IN (${DUP})`]],
 ['Rebuild the table with one row per email',["CREATE TABLE c2 AS SELECT * FROM customers GROUP BY lower(email)","DROP TABLE customers","ALTER TABLE c2 RENAME TO customers"]]]}];

export function createEngine(SQL) {
  const q = (db, s) => { const r = db.exec(s); return r.length ? r[0].values : []; };
  const open = (b) => { const d = new SQL.Database(b); d.run('PRAGMA foreign_keys=ON'); return d; };
  function seed(){
    const db=open();db.exec(SCHEMA);let s=41,id=0,b=0,p=0;const R=n=>(s=s*16807%2147483647)%n;
    const add=(name,email,login,pays,due,size=90)=>{id++;db.run('INSERT INTO customers(id,name,email,last_login) VALUES(?,?,?,?)',[id,name,email,login]);
      for(let i=0;i<pays;i++){const y=login&&login<CUT?2022+R(2):2025+R(2),d=`${y}-0${1+R(9)}-${10+R(18)}`;
        db.run('INSERT INTO payments VALUES(?,?,?,?)',[++p,id,size+R(size),d]);db.run('INSERT INTO bookings VALUES(?,?,?,?)',[++b,id,['Road','Hybrid','Cargo','E-bike'][R(4)],d])}
      for(let i=0;i<due;i++)db.run('INSERT INTO bookings VALUES(?,?,?,?)',[++b,id,['Hybrid','E-bike','Tandem'][R(3)],`2027-0${1+R(6)}-${10+R(18)}`])};
    const F='Amara Ben Chloe Dev Elin Farid Grace Hugo Isla Jonas Kavya Liam Mei Noah Olive Priya Quinn Rosa Sam Tara Umar Vera Will Yusuf Zoe Anya Callum Divya Ewan Freya'.split(' ');
    const L='Okafor Hughes Martin Rao Larsen Aziz Bennett Costa Murray Weber Nair Doyle Chen Fraser Hart Reddy Walsh Silva Cole Byrne Khan Novak Price Demir Lowe Petrov Grant Iyer Boyd Shaw'.split(' ');
    F.forEach((f,i)=>{const l=L[i],old=i%4===1,phone=i%9===5;
      add(f+' '+l,`${f}.${l}@mail.example`.toLowerCase(),phone?null:old?`2023-0${1+R(9)}-${10+R(18)}`:`2026-0${1+R(9)}-${10+R(18)}`,i%12===1?0:i%10===3?0:1+R(4),i%10===3||i%12===5||i===13?1:0)});
    add('Greatest Days Out Ltd','bookings@greatestdays.example','2026-11-20',9,3,700);
    add('Testbourne School','office@testbourne.example','2026-10-04',6,4,520);
    add('Maria Testa','maria.testa@mail.example','2026-09-15',4,1);
    add('Contest Cycling Club','rides@contestcycling.example','2026-11-02',7,2,360);
    add('Leo Attest','leo@attest.example','2023-05-11',3,1);
    add('James Wilson','james.wilson@mail.example','2026-08-19',3,1);
    add('James Wilson','jw.cycles@mail.example','2026-07-12',4,1);
    [['Nina Patel','nina.patel'],['Owen Reid','owen.reid'],['Sara Lind','sara.lind'],['Tom Beck','tom.beck']].forEach(([n,e])=>{add(n,e+'@mail.example','2026-03-14',3,1);add(n,e.replace(/(^|\.)\w/g,c=>c.toUpperCase())+'@mail.example','2026-10-21',2,1)});
    ['Test User','Test User 2','QA Checkout','asdf asdf','Test Refund','Demo Rider','QA Mobile'].forEach((n,i)=>add(n,`qa${i+1}${QA}`,'2026-11-1'+i,i%3?0:1,i%2,1));
    return db}
  function baseline(db) {
    const own = (r) => !String(r[2]).endsWith(QA);
    return {
      pay: q(db, 'SELECT p.id,p.amount,lower(c.email),c.name FROM payments p JOIN customers c ON c.id=p.customer_id').filter(own),
      due: q(db, `SELECT b.id,b.start_date,lower(c.email),c.name FROM bookings b JOIN customers c ON c.id=b.customer_id WHERE b.start_date>='${TODAY}'`).filter(own),
    };
  }
  function measure(db, bs) {
    const pay = new Map(), due = new Map(); let broken = false;
    try {
      q(db, 'SELECT p.id,p.amount,lower(c.email) FROM payments p JOIN customers c ON c.id=p.customer_id').forEach((r) => pay.set(r[0], r[1] + '|' + r[2]));
      q(db, 'SELECT b.id,b.start_date,lower(c.email) FROM bookings b JOIN customers c ON c.id=b.customer_id').forEach((r) => due.set(r[0], r[1] + '|' + r[2]));
    } catch (e) { broken = true; }
    const who = {}, hit = (r) => (who[r[2]] ??= { name: r[3], email: r[2], money: 0, due: 0 });
    let money = 0, n = 0, d = 0;
    bs.pay.forEach((r) => { if (pay.get(r[0]) !== r[1] + '|' + r[2]) { money += r[1]; n++; hit(r).money += r[1]; } });
    bs.due.forEach((r) => { if (due.get(r[0]) !== r[1] + '|' + r[2]) { d++; hit(r).due++; } });
    return { money, n, due: d, broken, who: Object.values(who).sort((a, b) => b.money - a.money || b.due - a.due), bad: broken || n > 0 || d > 0 };
  }
  const print = (db) => JSON.stringify(q(db, "SELECT name,sql FROM sqlite_master WHERE type='table' ORDER BY name")
    .map(([n, s]) => [n, s, q(db, `SELECT * FROM "${n.replace(/"/g, '""')}"`).map((r) => JSON.stringify(r)).sort()]));
  const changes = (db) => q(db, 'SELECT total_changes()')[0][0];
  // which customers still exist in a copy, and whether they are archived (null if the table is gone)
  const states = (db) => { try { return new Map(q(db, 'SELECT id,status FROM customers').map((r) => [r[0], r[1]])); } catch (e) { return new Map(); } };

  let live = seed(); const original = live.export(); live.run('PRAGMA foreign_keys=ON');
  let liveBytes = null, base = null;
  const snapshot = () => { liveBytes = live.export(); live.run('PRAGMA foreign_keys=ON'); base = baseline(live); };

  function step(run, sql) {
    const st = { sql, rows: null, cols: null, err: null, changed: 0 }; const b = changes(run.db);
    try { const r = run.db.exec(sql); if (r.length) { const x = r[r.length - 1]; st.cols = x.columns; st.rows = x.values; } } catch (e) { st.err = e.message; }
    st.changed = changes(run.db) - b; st.m = measure(run.db, run.base); st.states = states(run.db); run.steps.push(st); return st;
  }
  function finish(run) {
    try { run.db.exec('ROLLBACK'); run.rolled = true; } catch (e) { /* no open transaction */ }
    run.m = measure(run.db, run.base); run.print = print(run.db); run.states = states(run.db); run.done = null;
    if (run.goal) try { run.done = q(run.db, run.goal)[0][0] === 0; } catch (e) { run.done = false; }
    run.break = -1; if (run.m.bad) { let i = run.steps.length - 1; while (i > 0 && run.steps[i - 1].m.bad) i--; run.break = i; }
    run.state = 'done'; run.db.close(); run.db = null; return run;
  }
  /** Rehearse each plan in its own fresh copy of the live company. */
  function rehearse(plans, goal) {
    snapshot();
    return plans.map(([label, sqls, own]) => {
      const run = { label, goal, own: !!own, base, db: open(liveBytes), steps: [], state: 'run' };
      sqls.forEach((s) => step(run, s)); return finish(run);
    });
  }
  const good = (r) => r.state === 'done' && !r.m.bad && r.done !== false && r.steps.some((s) => s.changed > 0);
  const best = (runs) => runs.map((r, i) => [r, i]).filter(([r]) => good(r))
    .sort((a, b) => a[0].steps.filter((s) => s.changed).length - b[0].steps.filter((s) => s.changed).length)[0]?.[1] ?? -1;
  /** Replay a safe future on the live company; keep it only if the result is identical to the rehearsal. */
  function apply(run) {
    if (!good(run)) return { ok: false, reason: 'unsafe' };
    const was = totals();
    run.steps.forEach((s) => { try { live.exec(s.sql); } catch (e) { /* same error as the rehearsal */ } });
    try { live.exec('ROLLBACK'); } catch (e) { /* none open */ }
    const same = print(live) === run.print;
    if (!same) { live.close(); live = open(liveBytes); } else live.run('PRAGMA foreign_keys=ON');
    return { ok: same, was, now: totals() };
  }
  function restore() { live.close(); live = open(original); }
  const totals = () => { const g = (s) => q(live, s)[0][0] || 0;
    return { c: g("SELECT COUNT(*) FROM customers WHERE status='active'"), p: g('SELECT SUM(amount) FROM payments'), d: g(`SELECT COUNT(*) FROM bookings WHERE start_date>='${TODAY}'`) }; };
  /** Everyone in the original company, for drawing: id, name, email, money paid, upcoming bookings, staff test account? */
  const people = (() => { const d = open(original);
    const r = q(d, `SELECT id,name,lower(email),(SELECT COALESCE(SUM(amount),0) FROM payments WHERE customer_id=c.id),(SELECT COUNT(*) FROM bookings WHERE customer_id=c.id AND start_date>='${TODAY}') FROM customers c ORDER BY id`)
      .map(([id, name, email, paid, due]) => ({ id, name, email, paid, due, qa: email.endsWith(QA) }));
    d.close(); return r; })();
  return { rehearse, good, best, apply, restore, totals, people, liveStates: () => states(live) };
}

/** Split a typed SQL plan into statements, ignoring semicolons inside quotes. */
export function splitSQL(text) {
  const out = []; let cur = '', quote = null;
  for (const ch of String(text)) {
    if (quote) { cur += ch; if (ch === quote) quote = null; continue; }
    if (ch === "'" || ch === '"') { quote = ch; cur += ch; continue; }
    if (ch === ';') { if (cur.trim()) out.push(cur.trim()); cur = ''; continue; }
    cur += ch;
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}

export const gbp = (n) => '£' + Math.round(n).toLocaleString('en-GB');
export const plural = (n, w) => n + ' ' + w + (n === 1 ? '' : 's');
/** One short verdict for a finished future. */
export function verdict(r, good) {
  if (r.m.money) return [gbp(r.m.money) + ' lost', 'bad'];
  if (r.m.bad) return [r.m.due ? plural(r.m.due, 'booking') + ' lost' : 'Database broken', 'bad'];
  if (r.done === false) return ['Job not done', 'na'];
  if (!r.steps.some((s) => s.changed)) return ['Changed nothing', 'na'];
  return [good ? 'Safe, job done' : 'Nothing lost', 'ok'];
}
