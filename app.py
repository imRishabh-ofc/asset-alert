# © 2025 Rishabh Pandey. All rights reserved.


from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_sqlalchemy import SQLAlchemy
from models import db, Stock
from utils import fetch_nse_stock
import yfinance as yf
import requests, os, time
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("app.secret_key")   # required for flashing

# DB config (using SQLite for simplicity)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///stocks.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db.init_app(app)

# Discord webhook
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")

# Replace with your actual @Updates role ID
USER_ID = os.getenv("USER_ID")                         # <- PUT ACTUAL USER ID HERE
UPDATES_ROLE_ID = os.getenv("UPDATES_ROLE_ID")          # <- PUT ACTUAL ROLE ID HERE
def send_discord_alert(stock):
    message = (
        f"<@{USER_ID}> <@&{UPDATES_ROLE_ID}> @here\n\n"
        f"🎯 **Target Reached!**\n\n"
        f"**{stock.full_name}** ({stock.symbol})\n"
        f"Bought at ₹{stock.bought_price:.2f} | Qty: {stock.quantity}\n"
        f"Current Price: ₹{stock.current_price:.2f}\n"
        f"Target: {'₹' + str(stock.target_price) if not stock.use_percent else str(stock.target_percent) + '%'}"
    )

    payload = {
        "content": message,
        "allowed_mentions": {
            "parse": ["roles", "everyone"]
        }
    }

    try:
        response = requests.post(DISCORD_WEBHOOK_URL, json=payload)
        if response.status_code != 204:
            print(f"[!] Failed to send alert: {response.status_code} {response.text}")
    except Exception as e:
        print(f"[!] Discord alert error: {e}")

def send_discord_null(stock):
    message = (
        f"<@{USER_ID}> <@&{UPDATES_ROLE_ID}> @here\n\n"
        f"🎯 **Null Point!**\n\n"
        f"**{stock.full_name}** ({stock.symbol})\n"
        f"Bought at ₹{stock.bought_price:.2f} | Qty: {stock.quantity}\n"
        f"Current Price: ₹{stock.current_price:.2f}\n"
    )

    payload = {
        "content": message,
        "allowed_mentions": {
            "parse": ["roles", "everyone"]
        }
    }

    try:
        response = requests.post(DISCORD_WEBHOOK_URL, json=payload)
        if response.status_code != 204:
            print(f"[!] Failed to send alert: {response.status_code} {response.text}")
    except Exception as e:
        print(f"[!] Discord alert error: {e}")


# 404 PAGE NOT FOUND
@app.errorhandler(404)
def page_not_found(e):
    return render_template("404.html"), 404

# Average Calculator
@app.route('/average', methods=['GET', 'POST'])
def stock_avg():
    if request.method == 'POST':
        try:
            stock_id = int(request.form.get('stock_id'))
            prices = request.form.getlist('price[]')
            quantities = request.form.getlist('quantity[]')

            total_cost = 0
            total_qty = 0

            for p, q in zip(prices, quantities):
                if not p.strip() or not q.strip():
                    continue  # Skip empty fields

                price = float(p)
                qty = float(q)

                if qty <= 0:
                    flash("Quantity must be greater than 0.")
                    return redirect(url_for('stock_avg'))

                total_cost += price * qty
                total_qty += qty

            if total_qty == 0:
                flash("❌ Total quantity is zero. Cannot calculate average.")
                return redirect(url_for('stock_avg'))

            avg_price = total_cost / total_qty

            stock = Stock.query.get(stock_id)
            if stock:
                stock.bought_price = round(avg_price, 2)
                stock.quantity = total_qty
                db.session.commit()
                result_msg = f"✅ Average price updated: ₹{round(avg_price, 2)} for qty: {total_qty}"
            else:
                result_msg = "❌ Stock not found."

            # Pass to template via session
            session['avg_result'] = result_msg
            session['calculated'] = True

            return redirect(url_for('stock_avg'))

        except Exception as e:
            flash(f"❌ Error calculating average: {e}")
            return redirect(url_for('stock_avg'))

    # GET request
    stocks = Stock.query.all()
    avg_result = session.pop('avg_result', None)
    calculated = session.pop('calculated', False)
    return render_template("stock_avg.html", stocks=stocks, avg_result=avg_result, calculated=calculated)

# Home - Show all stocks with current price and P/L
@app.route('/')
def index():
    stocks = Stock.query.all()

    for stock in stocks:
        try:
            yf_symbol = stock.symbol if stock.symbol.endswith('.NS') else stock.symbol + '.NS'
            info = yf.Ticker(yf_symbol).fast_info
            current_price = info.get('lastPrice') or info.get('regularMarketPrice')
            stock.current_price = round(current_price, 2) if current_price else None
        except Exception as e:
            print(f"[!] Error fetching price for {stock.symbol}: {e}")
            stock.current_price = None

        # Calculate profit/loss
        if stock.current_price:
            stock.profit_loss = round((stock.current_price - stock.bought_price) * stock.quantity, 2)

            # Check if target is hit
            target_hit = False
            if stock.use_percent and stock.target_percent:
                gain_percent = ((stock.current_price - stock.bought_price) / stock.bought_price) * 100
                if gain_percent >= stock.target_percent:
                    target_hit = True
            elif not stock.use_percent and stock.target_price:
                if stock.current_price >= stock.target_price:
                    target_hit = True

            if target_hit and not stock.alerted:
                send_discord_alert(stock)
                stock.alerted = True
                db.session.commit()
            # Check if profil is null
            if stock.bought_price == stock.current_price:
                send_discord_null(stock)
        else:
            stock.profit_loss = None

    return render_template('index.html', stocks=stocks)


# Add a stock
@app.route('/add', methods=['GET', 'POST'])
def add_stock():
    if request.method == 'POST':
        symbol = request.form.get('symbol')
        bought_price = float(request.form.get('bought_price'))
        quantity = float(request.form.get('quantity'))
        use_percent = request.form.get('use_percent') == 'on'

        target_price = float(request.form.get('target_price')) if not use_percent else None
        target_percent = float(request.form.get('target_percent')) if use_percent else None

        yf_symbol = symbol if symbol.endswith('.NS') else symbol + '.NS'
        try:
            data = yf.Ticker(yf_symbol).info
            full_name = data.get('longName') or data.get('shortName')
            if not full_name:
                raise ValueError("Invalid symbol or no name found.")
        except Exception as e:
            print(f"[!] Error fetching name for {symbol}: {e}")
            flash(f"❌ Could not fetch stock data for '{symbol}'. Please check the ticker symbol.")
            return redirect(url_for('index'))

        stock = Stock(
            full_name=full_name,
            symbol=symbol,
            bought_price=bought_price,
            quantity=quantity,
            target_price=target_price,
            target_percent=target_percent,
            use_percent=use_percent,
            alerted=False  # Important!
        )
        db.session.add(stock)
        db.session.commit()
        return redirect(url_for('index'))

    return render_template('add_stock.html')


# Edit a stock
@app.route('/edit/<int:stock_id>', methods=['GET', 'POST'])
def edit_stock(stock_id):
    stock = Stock.query.get_or_404(stock_id)

    if request.method == 'POST':
        stock.symbol = request.form.get('symbol')
        stock.bought_price = float(request.form.get('bought_price'))
        stock.quantity = float(request.form.get('quantity'))
        use_percent = request.form.get('use_percent') == 'on'

        stock.use_percent = use_percent
        stock.target_price = float(request.form.get('target_price')) if not use_percent else None
        stock.target_percent = float(request.form.get('target_percent')) if use_percent else None
        stock.alerted = False  # Reset alert on edit

        # Update name
        yf_symbol = stock.symbol if stock.symbol.endswith('.NS') else stock.symbol + '.NS'
        try:
            data = yf.Ticker(yf_symbol).info
            stock.full_name = data.get('longName') or data.get('shortName') or stock.symbol
        except Exception as e:
            print(f"[!] Error fetching name for {stock.symbol}: {e}")
            stock.full_name = stock.symbol

        db.session.commit()
        return redirect(url_for('index'))

    return render_template('edit_stock.html', stock=stock)


# Delete a stock
@app.route('/delete/<int:stock_id>', methods=['GET', 'POST'])
def delete_stock(stock_id):
    stock = Stock.query.get_or_404(stock_id)

    if request.method == 'POST':
        db.session.delete(stock)
        db.session.commit()
        return redirect(url_for('index'))

    return render_template('delete_stock.html', stock=stock)


# Preview live stock data
@app.route('/preview/<symbol>')
def preview_stock(symbol):
    data = fetch_nse_stock(symbol)
    if data:
        return data
    return {"error": "Stock data not found"}, 404


if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True, host='0.0.0.0', port='8080')