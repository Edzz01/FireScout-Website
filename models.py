from database import db
from flask_login import UserMixin


class User(UserMixin, db.Model):

    id = db.Column(db.Integer, primary_key=True)

    username = db.Column(
        db.String(50),
        unique=True,
        nullable=False
    )

    password = db.Column(
        db.String(255),
        nullable=False
    )


class RobotStatus(db.Model):

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    battery = db.Column(db.Integer)

    temperature = db.Column(db.Float)

    fire_detected = db.Column(db.Boolean)

    confidence = db.Column(db.Float)

    mode = db.Column(db.String(20))


class SystemLock(db.Model):

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    user_id = db.Column(
        db.Integer,
        nullable=False
    )

    last_seen = db.Column(
        db.Float,
        nullable=False
    )
