# © 2025 Rishabh Pandey. All rights reserved.

from flask_sqlalchemy import SQLAlchemy
import time

db = SQLAlchemy()

class Stock(db.Model):
    __tablename__ = 'stocks'

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(100), nullable=False)
    symbol = db.Column(db.String(10), nullable=False)
    bought_price = db.Column(db.Float, nullable=False)
    quantity = db.Column(db.Integer, nullable=False)

    # Only target price (no percent-based targets anymore)
    target_price = db.Column(db.Float, nullable=True)

    # Store latest fetched values
    current_price = db.Column(db.Float, nullable=True)
    profit_loss = db.Column(db.Float, nullable=True)

    # Timer-based alert system
    last_alert_time = db.Column(db.Float, default=0.0)  # epoch timestamp

    def __repr__(self):
        return f"<Stock {self.symbol} ({self.full_name})>"