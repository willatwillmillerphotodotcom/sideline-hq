import os, sqlite3, json, secrets, csv, io, datetime, time
from zoneinfo import ZoneInfo
from werkzeug.middleware.proxy_fix import ProxyFix
from flask import Flask, request, session, redirect, url_for, render_template_string, abort, Response
from werkzeug.security import generate_password_hash, check_password_hash
app=Flask(__name__); app.secret_key=os.environ.get('SECRET_KEY') or secrets.token_hex(32)
PROD=os.environ.get('RENDER')=='true'
if PROD and not os.environ.get('SECRET_KEY'): raise RuntimeError('SECRET_KEY required')
app.config.update(SESSION_COOKIE_SECURE=PROD, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', MAX_CONTENT_LENGTH=65536)
if PROD: app.wsgi_app=ProxyFix(app.wsgi_app,x_proto=1)
DB=os.environ.get('DB_PATH','sideline.db')
os.makedirs(os.path.dirname(os.path.abspath(DB)),exist_ok=True)
def today(): return datetime.datetime.now(ZoneInfo('America/New_York')).date()
TASKS=['Date and location confirmed','Roster received','Registration created','Flyer sent','Team schedule completed','Graphics prepared','Equipment ready','Final instructions sent','Images backed up','Gallery published','Products delivered']
def db():
 c=sqlite3.connect(DB,timeout=20); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); return c
def init():
 with db() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS login_attempts(ip TEXT,stamp REAL); CREATE TABLE IF NOT EXISTS admins(name TEXT PRIMARY KEY,password TEXT); CREATE TABLE IF NOT EXISTS employees(id INTEGER PRIMARY KEY,name TEXT UNIQUE,rate REAL DEFAULT 0,email TEXT,phone TEXT); CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,name TEXT,location TEXT,notes TEXT,season TEXT); CREATE TABLE IF NOT EXISTS shifts(id INTEGER PRIMARY KEY,job INTEGER REFERENCES jobs(id),day TEXT,start TEXT,end TEXT,capacity INTEGER,published INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS crew(shift INTEGER REFERENCES shifts(id),employee INTEGER REFERENCES employees(id),role TEXT DEFAULT 'Pending',hours REAL,rate REAL,PRIMARY KEY(shift,employee)); CREATE TABLE IF NOT EXISTS checks(job INTEGER,task TEXT,done INTEGER DEFAULT 0,PRIMARY KEY(job,task));''')
  if not c.execute('SELECT 1 FROM admins').fetchone():
   password=os.environ.get('ADMIN_PASSWORD');
   if not password or len(password)<12: raise RuntimeError('Set ADMIN_PASSWORD to at least 12 characters before first launch')
   c.execute('INSERT INTO admins VALUES (?,?)',(os.environ.get('ADMIN_USER','admin'),generate_password_hash(password)))
  if not c.execute('SELECT 1 FROM employees').fetchone():
   for r in json.load(open(os.path.join(os.path.dirname(__file__),'historical.json')))['Dropdown']:
    if isinstance(r[0],str) and r[0].strip(): c.execute('INSERT OR IGNORE INTO employees(name) VALUES (?)',(r[0].strip(),))
init()
BASE='''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>Sideline HQ</title><style>body{font:16px system-ui;background:#eef2f6;color:#17283b;margin:0}header{background:#14263b;color:white;padding:22px;font-size:25px;font-weight:800;letter-spacing:2px}main{max-width:1000px;margin:auto;padding:20px}nav{display:flex;gap:15px;flex-wrap:wrap;margin-bottom:20px}a{color:#245b87}section{background:white;border:1px solid #d9e1e8;border-radius:12px;padding:18px;margin:12px 0}input,select,textarea,button{font:inherit;padding:9px;margin:5px 3px;border:1px solid #b8c6d4;border-radius:6px;max-width:95%}button{background:#245b87;color:white;cursor:pointer}label{display:block}small{color:#526577}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:8px;border-bottom:1px solid #ddd}h2,h3{margin:8px 0}form{margin:8px 0}.scroll{overflow:auto}</style><header>SIDELINE HQ</header><main><nav><a href="/">Crew portal</a><a href="/admin">Admin HQ</a>{% if session.get('admin') %}<a href="/employees">Employees</a><a href="/history">Historical archive</a><a href="/payroll">Payroll CSV</a><a href="/logout">Log out</a>{% endif %}</nav>{{body|safe}}</main>'''
def page(t,**kw): return render_template_string(BASE,body=render_template_string(t,**kw))
def admin():
 if not session.get('admin'): abort(403)
def csrf():
 if request.form.get('token')!=session.get('token'): abort(403)
@app.before_request
def guard():
 if 'token' not in session: session['token']=secrets.token_hex(24)
 if request.method=='POST': csrf()
F='<input type="hidden" name="token" value="{{session.token}}">'
@app.route('/login',methods=['GET','POST'])
def login():
 if request.method=='POST':
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   c.execute('DELETE FROM login_attempts WHERE stamp<?',(time.time()-900,))
   ip=request.headers.get('X-Forwarded-For',request.remote_addr or '').split(',')[-1].strip() if PROD else request.remote_addr
   if c.execute('SELECT count(*) FROM login_attempts WHERE ip=?',(ip,)).fetchone()[0]>=10: abort(429)
   c.execute('INSERT INTO login_attempts VALUES (?,?)',(ip,time.time()))
  with db() as c: r=c.execute('SELECT * FROM admins WHERE name=?',(request.form['name'],)).fetchone()
  if r and check_password_hash(r['password'],request.form['password']): session.clear(); session['admin']=r['name']; return redirect('/admin')
  abort(403)
 return page('<section><h2>Admin login</h2><form method=post>'+F+'<input name=name required placeholder="Username"><input name=password type=password required placeholder="Password"><button>Log in</button></form></section>')
@app.get('/health')
def health():
 with db() as c: c.execute('SELECT 1').fetchone()
 return 'ok'
@app.route('/logout')
def logout(): session.clear(); return redirect('/')
@app.route('/admin')
def dashboard():
 if not session.get('admin'): return redirect('/login')
 with db() as c: jobs=c.execute('SELECT * FROM jobs ORDER BY id DESC').fetchall(); shifts=c.execute('SELECT s.*, (SELECT count(*) FROM crew WHERE shift=s.id) filled FROM shifts s').fetchall()
 return page('''<h2>Operations dashboard</h2><section><h3>Create job</h3><form method=post action=/job>'''+F+'''<input name=name placeholder="Organization / job" required><input name=location placeholder="Address" required><input name=season value="Spring 2027"><textarea name=notes placeholder="Crew instructions"></textarea><button>Create draft</button></form></section>{% for j in jobs %}<section><h3><a href="/job/{{j.id}}">{{j.name}}</a></h3>{{j.season}} · {{j.location}}{% for s in shifts if s.job==j.id %}<p>{{s.day}} · {{s.start}}–{{s.end}} · {{s.filled}}/{{s.capacity}} staffed · {{'Published' if s.published else 'Draft'}}</p>{% endfor %}</section>{% endfor %}''',jobs=jobs,shifts=shifts)
@app.post('/job')
def create():
 admin(); f=request.form
 with db() as c:
  j=c.execute('INSERT INTO jobs(name,location,notes,season) VALUES (?,?,?,?)',(f['name'],f['location'],f['notes'],f['season'])).lastrowid
  c.executemany('INSERT INTO checks(job,task) VALUES (?,?)',[(j,t) for t in TASKS])
 return redirect('/job/'+str(j))
@app.route('/job/<int:j>',methods=['GET','POST'])
def job(j):
 admin(); f=request.form
 with db() as c:
  if request.method=='POST':
   a=f['action']
   if a=='shift':
    if f['end']<=f['start'] or not 1<=int(f['capacity'])<=30: abort(400)
    c.execute('INSERT INTO shifts(job,day,start,end,capacity) VALUES (?,?,?,?,?)',(j,f['day'],f['start'],f['end'],int(f['capacity'])))
   elif a=='publish': c.execute('UPDATE shifts SET published=1-published WHERE id=? AND job=?',(f['shift'],j))
   elif a=='check': c.execute('UPDATE checks SET done=1-done WHERE job=? AND task=?',(j,f['task']))
   elif a=='edit': c.execute('UPDATE jobs SET name=?,location=?,notes=?,season=? WHERE id=?',(f['name'],f['location'],f['notes'],f['season'],j))
   elif a=='crew':
    h=float(f['hours']) if f['hours'] else None
    if h is not None and not 0<=h<=24: abort(400)
    c.execute('UPDATE crew SET role=?,hours=? WHERE shift=? AND employee=? AND shift IN (SELECT id FROM shifts WHERE job=?)',(f['role'],h,f['shift'],f['employee'],j))
   return redirect(request.path)
  item=c.execute('SELECT * FROM jobs WHERE id=?',(j,)).fetchone(); shifts=c.execute('SELECT * FROM shifts WHERE job=?',(j,)).fetchall(); checks=c.execute('SELECT * FROM checks WHERE job=?',(j,)).fetchall(); crew=c.execute('SELECT crew.*,employees.name FROM crew JOIN employees ON employee=employees.id JOIN shifts ON shift=shifts.id WHERE shifts.job=?',(j,)).fetchall()
 if not item: abort(404)
 return page('''<h2>{{item.name}}</h2><section><form method=post>'''+F+'''<input type=hidden name=action value=edit><input name=name value="{{item.name}}" required><input name=location value="{{item.location}}" required><input name=season value="{{item.season}}"><textarea name=notes>{{item.notes}}</textarea><button>Save details</button></form></section><section><h3>Add photo date</h3><form method=post>'''+F+'''<input type=hidden name=action value=shift><label>Date <input type=date name=day required></label><label>Arrival <input type=time name=start required></label><label>Departure <input type=time name=end required></label><label>Staff needed <input type=number name=capacity min=1 max=30 value=6 required></label><button>Add date</button></form></section>{% for s in shifts %}<section><h3>{{s.day}} · {{s.start}}–{{s.end}}</h3><form method=post>'''+F+'''<input type=hidden name=action value=publish><input type=hidden name=shift value={{s.id}}><button>{{'Unpublish' if s.published else 'Publish to crew'}}</button></form><p>Capacity: {{s.capacity}}</p>{% for p in crew if p.shift==s.id %}<form method=post>'''+F+'''<input type=hidden name=action value=crew><input type=hidden name=shift value={{s.id}}><input type=hidden name=employee value={{p.employee}}>{{p.name}} <input name=role value="{{p.role}}"><input type=number name=hours min=0 max=24 step=.01 placeholder="Actual hours" value="{{p.hours if p.hours is not none else ''}}"><button>Save</button></form>{% endfor %}</section>{% endfor %}<section><h3>Preparation & production</h3>{% for t in checks %}<form method=post>'''+F+'''<input type=hidden name=action value=check><input type=hidden name=task value="{{t.task}}"><button>{{'✓' if t.done else '○'}}</button> {{t.task}}</form>{% endfor %}</section><section><h3>Invite crew</h3><p>Share this portal: <a href="{{request.url_root}}">{{request.url_root}}</a></p><a href="mailto:?subject=Sideline%20HQ%20photo%20day&body={{request.url_root|urlencode}}">Open email draft</a> · <a href="sms:?body={{request.url_root|urlencode}}">Open text draft</a></section>''',item=item,shifts=shifts,checks=checks,crew=crew)
@app.route('/',methods=['GET','POST'])
def portal():
 if request.method=='POST':
  session['employee']=int(request.form['employee']); return redirect('/')
 with db() as c:
  people=c.execute('SELECT id,name FROM employees ORDER BY name').fetchall(); shifts=c.execute('SELECT s.*,j.name,j.location,j.notes FROM shifts s JOIN jobs j ON j.id=s.job WHERE published=1 AND day>=? ORDER BY day,start',(today().isoformat(),)).fetchall(); crew=c.execute('SELECT crew.shift,crew.employee,crew.role,employees.name FROM crew JOIN employees ON employee=employees.id').fetchall()
 return page('''<h2>Crew portal</h2><section><form method=post>'''+F+'''<select name=employee required><option value="">Select your name</option>{% for p in people %}<option value={{p.id}} {{'selected' if session.get('employee')==p.id else ''}}>{{p.name}}</option>{% endfor %}</select><button>Continue</button></form></section>{% for s in shifts %}{% set members=crew|selectattr('shift','equalto',s.id)|list %}{% set mine=members|selectattr('employee','equalto',session.get('employee'))|list %}{% if members|length<s.capacity or mine %}<section><h3>{{s.name}}</h3><p>{{s.day}} · {{s.start}}–{{s.end}} · {{s.location}}</p><p>{{s.notes}}</p><p>{{members|length}}/{{s.capacity}} filled</p><p>Crew: {% for p in members %}{{p.name}} ({{p.role}}) · {% endfor %}</p>{% if session.get('employee') %}<form method=post action=/signup/{{s.id}}>'''+F+'''<input type=hidden name=action value={{'cancel' if mine else 'join'}}><button>{{'Cancel assignment' if mine else 'Sign me up'}}</button></form>{% if mine %}<a href=/calendar/{{s.id}}>Add to calendar (.ics)</a>{% endif %}{% endif %}</section>{% endif %}{% endfor %}''',people=people,shifts=shifts,crew=crew)
@app.post('/signup/<int:s>')
def signup(s):
 e=session.get('employee');
 if not e: abort(403)
 with db() as c:
  c.execute('BEGIN IMMEDIATE'); sh=c.execute('SELECT * FROM shifts WHERE id=? AND published=1',(s,)).fetchone(); p=c.execute('SELECT * FROM employees WHERE id=?',(e,)).fetchone()
  if not sh or not p: abort(404)
  if request.form['action']=='cancel': c.execute('DELETE FROM crew WHERE shift=? AND employee=? AND hours IS NULL',(s,e))
  else:
   if sh['day']<today().isoformat() or c.execute('SELECT count(*) FROM crew WHERE shift=?',(s,)).fetchone()[0]>=sh['capacity']: abort(409)
   if c.execute('SELECT 1 FROM crew JOIN shifts ON shift=shifts.id WHERE employee=? AND day=? AND start<? AND end>?',(e,sh['day'],sh['end'],sh['start'])).fetchone(): abort(409,'Conflicting assignment')
   c.execute('INSERT OR IGNORE INTO crew(shift,employee,rate) VALUES (?,?,?)',(s,e,p['rate']))
 return redirect('/')
@app.route('/employees',methods=['GET','POST'])
def employees():
 admin(); f=request.form
 with db() as c:
  if request.method=='POST':
   if f.get('action')=='admin':
    if len(f['password'])<12: abort(400)
    c.execute('INSERT INTO admins VALUES (?,?)',(f['name'],generate_password_hash(f['password'])))
   else:
    rate=float(f['rate']);
    if rate<0: abort(400)
    c.execute('INSERT INTO employees(name,rate,email,phone) VALUES (?,?,?,?) ON CONFLICT(name) DO UPDATE SET rate=excluded.rate,email=excluded.email,phone=excluded.phone',(f['name'],rate,f['email'],f['phone']))
   return redirect('/employees')
  people=c.execute('SELECT * FROM employees ORDER BY name').fetchall()
 return page('''<h2>Employees</h2><section><form method=post>'''+F+'''<input name=name required placeholder="Name"><input name=rate type=number min=0 step=.01 required placeholder="Hourly rate"><input name=email type=email placeholder="Email"><input name=phone placeholder="Phone"><button>Add / update</button></form>{% for p in people %}<form method=post>'''+F+'''<input name=name value="{{p.name}}" readonly><input name=rate type=number min=0 step=.01 value={{p.rate}}><input name=email value="{{p.email or ''}}"><input name=phone value="{{p.phone or ''}}"><button>Save</button></form>{% endfor %}</section><section><h3>Add equal-access administrator</h3><form method=post>'''+F+'''<input type=hidden name=action value=admin><input name=name required><input name=password type=password minlength=12 required><button>Add admin</button></form></section>''',people=people)
@app.route('/history')
def history():
 admin(); data=json.load(open(os.path.join(os.path.dirname(__file__),'historical.json')))
 return page('''<h2>Historical workbook archive</h2><p>Original values preserved; ambiguous dates and staffing markers are not treated as confirmed assignments.</p>{% for name,rows in data.items() %}<section><h3>{{name}}</h3><div class=scroll><table>{% for r in rows %}<tr>{% for v in r %}<td>{{v if v is not none else ''}}</td>{% endfor %}</tr>{% endfor %}</table></div></section>{% endfor %}''',data=data)
@app.route('/payroll')
def payroll():
 admin(); out=io.StringIO(); w=csv.writer(out); w.writerow(['Employee','Job','Date','Actual hours','Hourly rate','Gross straight-time pay'])
 with db() as c:
  for r in c.execute('SELECT employees.name,jobs.name,day,hours,crew.rate,hours*crew.rate FROM crew JOIN employees ON employee=employees.id JOIN shifts ON shift=shifts.id JOIN jobs ON job=jobs.id WHERE hours IS NOT NULL'): w.writerow(list(r))
 return Response(out.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=payroll.csv'})
@app.route('/calendar/<int:s>')
def calendar(s):
 with db() as c: r=c.execute('SELECT shifts.*,jobs.name,jobs.location,jobs.notes,crew.role FROM shifts JOIN jobs ON job=jobs.id JOIN crew ON shift=shifts.id WHERE shifts.id=? AND employee=?',(s,session.get('employee'))).fetchone()
 if not r: abort(404)
 def esc(x): return str(x or '').replace('\\','\\\\').replace('\n','\\n').replace('\r','').replace(',','\\,').replace(';','\\;')
 def utc(t): return datetime.datetime.fromisoformat(r['day']+'T'+t).replace(tzinfo=ZoneInfo('America/New_York')).astimezone(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
 start=utc(r['start']); end=utc(r['end'])
 lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Sideline HQ//EN','BEGIN:VEVENT',f'UID:shift-{s}@sideline-hq', 'DTSTAMP:'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'),'DTSTART:'+start,'DTEND:'+end,'SUMMARY:'+esc(r['name']),'LOCATION:'+esc(r['location']),'DESCRIPTION:'+esc(r['role']+' — '+(r['notes'] or '')),'END:VEVENT','END:VCALENDAR']
 return Response('\r\n'.join(lines)+'\r\n',mimetype='text/calendar',headers={'Content-Disposition':'attachment; filename=photo-day.ics'})
if __name__=='__main__': app.run(host='127.0.0.1',port=8000)
