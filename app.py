from flask import Flask, render_template, request, redirect, url_for, flash, session, g
from werkzeug.security import generate_password_hash, check_password_hash
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'change-this-secret')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///db.sqlite3')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# Models
class Election(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    is_active = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    candidates = db.relationship('Candidate', backref='election', cascade="all, delete-orphan")
    voters = db.relationship('User', backref='election', cascade="all, delete-orphan")
    votes = db.relationship('Vote', backref='election', cascade="all, delete-orphan")

class Candidate(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    election_id = db.Column(db.Integer, db.ForeignKey('election.id'), nullable=False)

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), unique=False, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    is_admin = db.Column(db.Boolean, default=False)
    has_voted = db.Column(db.Boolean, default=False)
    election_id = db.Column(db.Integer, db.ForeignKey('election.id'), nullable=True)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)

class Vote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    voter_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    candidate_id = db.Column(db.Integer, db.ForeignKey('candidate.id'), nullable=False)
    rank = db.Column(db.Integer, nullable=False)  # 1,2,3
    election_id = db.Column(db.Integer, db.ForeignKey('election.id'), nullable=False)

# Create DB and seed admin if missing
# NOTE: Flask 3 removed before_first_request in some contexts; use before_serving for startup tasks.
@app.before_serving
def init_db():
    with app.app_context():
        db.create_all()
        admin = User.query.filter_by(username='admin').first()
        if not admin:
            admin = User(username='admin', password_hash=generate_password_hash('admin'), is_admin=True)
            db.session.add(admin)
            db.session.commit()

# Auth helpers
def current_user():
    uid = session.get('user_id')
    if not uid:
        return None
    return User.query.get(uid)

@app.before_request
def load_user():
    g.user = current_user()

def login_user(user):
    session['user_id'] = user.id

def logout_user():
    session.pop('user_id', None)

# Routes
@app.route('/')
def index():
    if g.user and g.user.is_admin:
        return redirect(url_for('admin_dashboard'))
    if g.user:
        return redirect(url_for('vote_page'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            flash('Вход выполнен', 'success')
            if user.is_admin:
                return redirect(url_for('admin_dashboard'))
            return redirect(url_for('vote_page'))
        flash('Неверный логин или пароль', 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    logout_user()
    flash('Вы вышли', 'info')
    return redirect(url_for('login'))

# Admin
def admin_required(fn):
    from functools import wraps
    @wraps(fn)
    def wrapper(*a, **kw):
        if not g.user or not g.user.is_admin:
            flash('Доступ запрещён', 'danger')
            return redirect(url_for('login'))
        return fn(*a, **kw)
    return wrapper

@app.route('/admin')
@admin_required
def admin_dashboard():
    elections = Election.query.order_by(Election.created_at.desc()).all()
    return render_template('admin_dashboard.html', elections=elections)

@app.route('/admin/election/new', methods=['GET', 'POST'])
@admin_required
def admin_new_election():
    if request.method == 'POST':
        title = request.form['title'].strip()
        if not title:
            flash('Название обязательно', 'danger')
        else:
            e = Election(title=title)
            db.session.add(e)
            db.session.commit()
            flash('Голосование создано', 'success')
            return redirect(url_for('admin_dashboard'))
    return render_template('admin_new_election.html')

@app.route('/admin/election/<int:eid>/candidates', methods=['GET', 'POST'])
@admin_required
def admin_candidates(eid):
    e = Election.query.get_or_404(eid)
    if request.method == 'POST':
        name = request.form['name'].strip()
        if name:
            c = Candidate(name=name, election=e)
            db.session.add(c)
            db.session.commit()
            flash('Кандидат добавлен', 'success')
        else:
            flash('Имя кандидата пустое', 'danger')
    return render_template('admin_candidates.html', election=e)

@app.route('/admin/election/<int:eid>/voters', methods=['GET', 'POST'])
@admin_required
def admin_voters(eid):
    e = Election.query.get_or_404(eid)
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        if username and password:
            u = User(username=username, password_hash=generate_password_hash(password), election=e)
            db.session.add(u)
            db.session.commit()
            flash('Голосующий добавлен', 'success')
        else:
            flash('Нужны логин и пароль', 'danger')
    return render_template('admin_voters.html', election=e)

@app.route('/admin/election/<int:eid>/start')
@admin_required
def admin_start(eid):
    e = Election.query.get_or_404(eid)
    # stop others
    for other in Election.query.filter(Election.id != eid).all():
        other.is_active = False
    e.is_active = True
    # reset votes/have_voted if desired? We'll keep votes unless admin clears.
    db.session.commit()
    flash('Голосование запущено', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/election/<int:eid>/stop')
@admin_required
def admin_stop(eid):
    e = Election.query.get_or_404(eid)
    e.is_active = False
    db.session.commit()
    flash('Голосование завершено', 'info')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/election/<int:eid>/results')
@admin_required
def admin_results(eid):
    e = Election.query.get_or_404(eid)
    # compute points: 1 -> 3, 2 -> 2, 3 ->1
    pts = {c.id: 0 for c in e.candidates}
    first_counts = {c.id: 0 for c in e.candidates}
    for v in e.votes:
        if v.rank == 1:
            pts[v.candidate_id] += 3
            first_counts[v.candidate_id] += 1
        elif v.rank == 2:
            pts[v.candidate_id] += 2
        elif v.rank == 3:
            pts[v.candidate_id] += 1
    table = []
    for c in e.candidates:
        table.append({
            'candidate': c,
            'points': pts.get(c.id, 0),
            'firsts': first_counts.get(c.id, 0)
        })
    # sort by points desc, then firsts desc
    table.sort(key=lambda x: (-x['points'], -x['firsts'], x['candidate'].name))
    return render_template('admin_results.html', election=e, table=table)

@app.route('/admin/election/<int:eid>/clear_votes', methods=['POST'])
@admin_required
def admin_clear_votes(eid):
    e = Election.query.get_or_404(eid)
    Vote.query.filter_by(election_id=e.id).delete()
    # reset has_voted for voters of this election
    for u in e.voters:
        u.has_voted = False
    db.session.commit()
    flash('Голоса очищены', 'success')
    return redirect(url_for('admin_results', eid=e.id))

# Voter pages
@app.route('/vote', methods=['GET'])
def vote_page():
    if not g.user or g.user.is_admin:
        flash('Требуется вход под голосующим', 'danger')
        return redirect(url_for('login'))
    # find active election for this user: either election assigned or global active
    election = None
    if g.user.election:
        if g.user.election.is_active:
            election = g.user.election
    else:
        election = Election.query.filter_by(is_active=True).first()
    if not election:
        flash('Нет активного голосования', 'info')
        return render_template('vote_inactive.html')
    if g.user.has_voted:
        flash('Вы уже голосовали', 'info')
        return redirect(url_for('vote_result_summary', eid=election.id))
    candidates = election.candidates
    return render_template('vote.html', election=election, candidates=candidates)

@app.route('/vote/submit', methods=['POST'])
def vote_submit():
    if not g.user or g.user.is_admin:
        flash('Требуется вход под голосующим', 'danger')
        return redirect(url_for('login'))
    election = None
    if g.user.election and g.user.election.is_active:
        election = g.user.election
    else:
        election = Election.query.filter_by(is_active=True).first()
    if not election:
        flash('Нет активного голосования', 'danger')
        return redirect(url_for('vote_page'))
    if g.user.has_voted:
        flash('Вы уже голосовали', 'info')
        return redirect(url_for('vote_result_summary', eid=election.id))
    try:
        first = int(request.form['first'])
        second = int(request.form['second'])
        third = int(request.form['third'])
    except:
        flash('Выберите кандидатов', 'danger')
        return redirect(url_for('vote_page'))
    if len({first, second, third}) != 3:
        flash('Кандидаты должны быть различными', 'danger')
        return redirect(url_for('vote_page'))
    # validate ids belong to election
    ids = [c.id for c in election.candidates]
    if not all(x in ids for x in (first, second, third)):
        flash('Некорректный выбор', 'danger')
        return redirect(url_for('vote_page'))
    # record votes
    db.session.add(Vote(voter_id=g.user.id, candidate_id=first, rank=1, election_id=election.id))
    db.session.add(Vote(voter_id=g.user.id, candidate_id=second, rank=2, election_id=election.id))
    db.session.add(Vote(voter_id=g.user.id, candidate_id=third, rank=3, election_id=election.id))
    g.user.has_voted = True
    db.session.commit()
    flash('Спасибо за голос!', 'success')
    return redirect(url_for('vote_result_summary', eid=election.id))

@app.route('/vote/result/<int:eid>')
def vote_result_summary(eid):
    e = Election.query.get_or_404(eid)
    # show summary for voter: who leads
    pts = {c.id: 0 for c in e.candidates}
    first_counts = {c.id: 0 for c in e.candidates}
    for v in e.votes:
        if v.rank == 1:
            pts[v.candidate_id] += 3
            first_counts[v.candidate_id] += 1
        elif v.rank == 2:
            pts[v.candidate_id] += 2
        elif v.rank == 3:
            pts[v.candidate_id] += 1
    table = []
    for c in e.candidates:
        table.append({
            'candidate': c,
            'points': pts.get(c.id, 0),
            'firsts': first_counts.get(c.id, 0)
        })
    table.sort(key=lambda x: (-x['points'], -x['firsts'], x['candidate'].name))
    return render_template('vote_result.html', election=e, table=table)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))
