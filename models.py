# © 2025 Rishabh Pandey. All rights reserved.


from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

class Stock(db.Model):
    __tablename__ = 'stocks'

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(100), nullable=False)
    symbol = db.Column(db.String(10), nullable=False)
    bought_price = db.Column(db.Float, nullable=False)
    quantity = db.Column(db.Integer, nullable=False)

    # Targets
    target_price = db.Column(db.Float, nullable=True)
    target_percent = db.Column(db.Float, nullable=True)
    use_percent = db.Column(db.Boolean, default=False)  # True → use percent, False → use price

    # Flags
    alerted = db.Column(db.Boolean, default=False)  # True if alert has been sent

    def __repr__(self):
        return f"<Stock {self.symbol} ({self.full_name})>"
