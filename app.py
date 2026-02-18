from flask import Flask, render_template, redirect, url_for, request, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = 'secretkey'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///database.db'
app.config['UPLOAD_FOLDER'] = 'static/uploads'

db = SQLAlchemy(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

STATUS_PENDING = "Pending"
STATUS_IN_PROGRESS = "In Progress"
STATUS_RESOLVED = "Resolved"
STATUS_REJECTED = "Rejected"
ALL_STATUSES = [STATUS_PENDING, STATUS_IN_PROGRESS, STATUS_RESOLVED, STATUS_REJECTED]

# ---------------- MODELS ----------------

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    email = db.Column(db.String(100), unique=True)
    password = db.Column(db.String(200))
    flat_number = db.Column(db.String(20))
    role = db.Column(db.String(20), default="resident")

    complaints = db.relationship('Complaint', backref='user', lazy=True)



class Complaint(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200))
    description = db.Column(db.Text)
    category = db.Column(db.String(100))
    image = db.Column(db.String(200))
    status = db.Column(db.String(50), default="Pending")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    status_logs = db.relationship(
        'ComplaintStatusLog',
        backref='complaint',
        lazy=True,
        cascade='all, delete-orphan',
        order_by='ComplaintStatusLog.changed_at'
    )


class ComplaintStatusLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    complaint_id = db.Column(db.Integer, db.ForeignKey('complaint.id'), nullable=False)
    status = db.Column(db.String(50), nullable=False)
    changed_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


def add_status_log(complaint, status, changed_at=None):
    timestamp = changed_at or datetime.utcnow()
    log = ComplaintStatusLog(
        complaint_id=complaint.id,
        status=status,
        changed_at=timestamp
    )
    db.session.add(log)


def get_next_statuses(current_status):
    return [status for status in ALL_STATUSES if status != current_status]



# SQLAlchemy 2.0 Fix
@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ---------------- ROUTES ----------------

@app.route('/')
def home():
    return render_template('home.html')


# ---------------- USER LOGIN ----------------
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = User.query.filter_by(
            email=request.form['email'],
            role="resident"
        ).first()

        if user and check_password_hash(user.password, request.form['password']):
            login_user(user)
            return redirect(url_for('dashboard'))

        flash("Invalid User Credentials")

    return render_template('login.html')


# ---------------- ADMIN LOGIN ----------------
@app.route('/admin-login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        admin = User.query.filter_by(
            email=request.form['email'],
            role="admin"
        ).first()

        if admin and check_password_hash(admin.password, request.form['password']):
            login_user(admin)
            return redirect(url_for('admin_dashboard'))

        flash("Invalid Admin Credentials")

    return render_template('admin_login.html')


# ---------------- REGISTER ----------------
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        hashed_password = generate_password_hash(request.form['password'])

        user = User(
            name=request.form['name'],
            email=request.form['email'],
            password=hashed_password,
            flat_number=request.form['flat'],
            role="resident"
        )

        db.session.add(user)
        db.session.commit()

        flash("Registered Successfully!")
        return redirect(url_for('login'))

    return render_template('register.html')


# ---------------- USER DASHBOARD ----------------
@app.route('/dashboard')
@login_required
def dashboard():
    if current_user.role != "resident":
        return redirect(url_for('admin_dashboard'))

    complaints = Complaint.query.filter_by(user_id=current_user.id).all()
    return render_template(
        'dashboard.html',
        complaints=complaints,
        status_pending=STATUS_PENDING,
        status_in_progress=STATUS_IN_PROGRESS,
        status_resolved=STATUS_RESOLVED,
        status_rejected=STATUS_REJECTED
    )


# ---------------- ADD COMPLAINT ----------------
@app.route('/add', methods=['GET', 'POST'])
@login_required
def add_complaint():
    if current_user.role != "resident":
        return redirect(url_for('admin_dashboard'))

    if request.method == 'POST':
        file = request.files['image']
        filename = None

        if file and file.filename != "":
            filename = file.filename
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))

        complaint = Complaint(
            title=request.form['title'],
            description=request.form['description'],
            category=request.form['category'],
            image=filename,
            status=STATUS_PENDING,
            user_id=current_user.id
        )

        db.session.add(complaint)
        db.session.flush()
        add_status_log(
            complaint,
            STATUS_PENDING,
            changed_at=complaint.created_at or datetime.utcnow()
        )
        db.session.commit()

        return redirect(url_for('dashboard'))

    return render_template('add_complaint.html')


# ---------------- ADMIN DASHBOARD ----------------
@app.route('/admin')
@login_required
def admin_dashboard():
    if current_user.role != "admin":
        return redirect(url_for('login'))

    complaints = Complaint.query.order_by(Complaint.created_at.desc()).all()
    next_status_options = {
        complaint.id: get_next_statuses(complaint.status)
        for complaint in complaints
    }
    return render_template(
        'admin_dashboard.html',
        complaints=complaints,
        next_status_options=next_status_options,
        status_pending=STATUS_PENDING,
        status_in_progress=STATUS_IN_PROGRESS,
        status_resolved=STATUS_RESOLVED,
        status_rejected=STATUS_REJECTED
    )


# ---------------- UPDATE STATUS ----------------
@app.route('/update/<int:id>', methods=['POST'])
@login_required
def update_status(id):
    if current_user.role != "admin":
        return redirect(url_for('login'))

    complaint = db.session.get(Complaint, id)

    if complaint:
        new_status = request.form.get('status', '').strip()
        allowed_next = get_next_statuses(complaint.status)

        if not complaint.status_logs:
            add_status_log(
                complaint,
                complaint.status,
                changed_at=complaint.created_at or datetime.utcnow()
            )

        if new_status in allowed_next:
            complaint.status = new_status
            add_status_log(complaint, new_status)
            db.session.commit()
        else:
            flash("Invalid status update for this complaint.")

    return redirect(url_for('admin_dashboard'))


# ---------------- LOGOUT ----------------
@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('home'))


# ---------------- RUN ----------------
if __name__ == "__main__":
    with app.app_context():
        db.create_all()

    app.run(debug=True)
