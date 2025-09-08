# © 2025 Rishabh Pandey. All rights reserved.

from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_sqlalchemy import SQLAlchemy
from models import db, Stock
from utils import fetch_nse_stock
import yfinance as yf
import requests, os, time
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed

# ------------ Setup ------------ #
load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("secret_app_key")   # required for flashing

# Database (SQLite for simplicity)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///stocks.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db.init_app(app)

# Discord configs
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")
USER_ID = os.getenv("USER_ID")           # Replace with your actual user ID
UPDATES_ROLE_ID = os.getenv("UPDATES_ROLE_ID")  # Replace with your role ID

# Alert cooldown (seconds)
ALERT_COOLDOWN = 30   # 30 seconds


# ------------ Discord Helpers ------------ #
def send_discord_alert(stock):
    """Send target reached alert to Discord with rate-limit handling."""
    message = (
        f"<@{USER_ID}> <@&{UPDATES_ROLE_ID}> @here\n\n"
        f"🎯 **Target Reached!**\n\n"
        f"**{stock.full_name}** ({stock.symbol})\n"
        f"Bought at ₹{stock.bought_price:.2f} | Qty: {stock.quantity}\n"
        f"Current Price: ₹{stock.current_price:.2f}\n"
        f"Target: ₹{stock.target_price:.2f}"
    )
    payload = {"content": message, "allowed_mentions": {"parse": ["roles", "everyone"]}}
    try:
        response = requests.post(DISCORD_WEBHOOK_URL, json=payload)
        if response.status_code == 429:  # rate-limited
            retry_after = response.json().get("retry_after", 1)
            print(f"[!] Rate limited. Retrying after {retry_after}s...")
            time.sleep(retry_after)
            return send_discord_alert(stock)  # retry
        elif response.status_code != 204:
            print(f"[!] Failed to send alert: {response.status_code} {response.text}")
    except Exception as e:
        print(f"[!] Discord alert error: {e}")


def send_discord_null(stock):
    """Send null point (breakeven) alert to Discord with rate-limit handling."""
    message = (
        f"<@{USER_ID}> <@&{UPDATES_ROLE_ID}> @here\n\n"
        f"⚖ **Null Point!**\n\n"
        f"**{stock.full_name}** ({stock.symbol})\n"
        f"Bought at ₹{stock.bought_price:.2f} | Qty: {stock.quantity}\n"
        f"Current Price: ₹{stock.current_price:.2f}\n"
    )
    payload = {"content": message, "allowed_mentions": {"parse": ["roles", "everyone"]}}
    try:
        response = requests.post(DISCORD_WEBHOOK_URL, json=payload)
        if response.status_code == 429:  # rate-limited
            retry_after = response.json().get("retry_after", 1)
            print(f"[!] Rate limited. Retrying after {retry_after}s...")
            time.sleep(retry_after)
            return send_discord_null(stock)  # retry
        elif response.status_code != 204:
            print(f"[!] Failed to send alert: {response.status_code} {response.text}")
    except Exception as e:
        print(f"[!] Discord alert error: {e}")


def can_send_alert(stock):
    """Check if cooldown has passed before sending a new alert."""
    now = time.time()
    return (now - (stock.last_alert_time or 0)) > ALERT_COOLDOWN


# ------------ Error Pages ------------ #
@app.errorhandler(404)
def page_not_found(e):
    return render_template("404.html"), 404


# ------------ Average Calculator ------------ #
@app.route('/average', methods=['GET', 'POST'])
def stock_avg():
    """Recalculate average buy price of a stock."""
    if request.method == 'POST':
        try:
            stock_id = int(request.form.get('stock_id'))
            prices = request.form.getlist('price[]')
            quantities = request.form.getlist('quantity[]')

            total_cost, total_qty = 0, 0
            for p, q in zip(prices, quantities):
                if not p.strip() or not q.strip():
                    continue
                price, qty = float(p), float(q)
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
                stock.last_alert_time = 0.0  # reset timer
                db.session.commit()

                # Re-check alert conditions immediately
                try:
                    yf_symbol = stock.symbol if stock.symbol.endswith('.NS') else stock.symbol + '.NS'
                    info = yf.Ticker(yf_symbol).fast_info
                    stock.current_price = info.get('lastPrice') or info.get('regularMarketPrice')
                    if stock.current_price:
                        stock.current_price = round(stock.current_price, 2)

                        if stock.target_price and stock.current_price >= stock.target_price:
                            send_discord_alert(stock)
                            stock.last_alert_time = time.time()
                        elif stock.current_price == stock.bought_price:
                            send_discord_null(stock)
                            stock.last_alert_time = time.time()
                        db.session.commit()
                except Exception as e:
                    print(f"[!] Error checking alerts after average update: {e}")

                result_msg = f"✅ Average price updated: ₹{round(avg_price, 2)} for qty: {total_qty}"
            else:
                result_msg = "❌ Stock not found."

            session['avg_result'] = result_msg
            session['calculated'] = True
            return redirect(url_for('stock_avg'))

        except Exception as e:
            flash(f"❌ Error calculating average: {e}")
            return redirect(url_for('stock_avg'))

    # GET request → render template
    stocks = Stock.query.all()
    avg_result = session.pop('avg_result', None)
    calculated = session.pop('calculated', False)
    return render_template("stock_avg.html", stocks=stocks, avg_result=avg_result, calculated=calculated)


# ------------ Home Dashboard ------------ #
@app.route('/')
def index():
    """Show all stocks with current prices and P/L, using parallel fetching."""
    stocks = Stock.query.all()

    def fetch_price(stock):
        """Fetch live price + calculate P/L for one stock."""
        try:
            yf_symbol = stock.symbol if stock.symbol.endswith('.NS') else stock.symbol + '.NS'
            info = yf.Ticker(yf_symbol).fast_info
            current_price = info.get('lastPrice') or info.get('regularMarketPrice')

            if current_price:
                stock.current_price = round(current_price, 2)
                stock.profit_loss = round((stock.current_price - stock.bought_price) * stock.quantity, 2)

                # Alerts
                if stock.target_price and stock.current_price >= stock.target_price:
                    if can_send_alert(stock):
                        send_discord_alert(stock)
                        stock.last_alert_time = time.time()

                elif stock.current_price == stock.bought_price:
                    if can_send_alert(stock):
                        send_discord_null(stock)
                        stock.last_alert_time = time.time()
            else:
                stock.current_price, stock.profit_loss = None, None
        except Exception as e:
            print(f"[!] Error fetching price for {stock.symbol}: {e}")
            stock.current_price, stock.profit_loss = None, None
        return stock

    # 🚀 Fetch all stock prices in parallel (ThreadPoolExecutor)
    with ThreadPoolExecutor(max_workers=10) as executor:
        list(executor.map(fetch_price, stocks))

    db.session.commit()
    return render_template('index.html', stocks=stocks)


# ------------ Add Stock ------------ #
@app.route('/add', methods=['GET', 'POST'])
def add_stock():
    """Add a new stock to the tracker."""
    if request.method == 'POST':
        symbol = request.form.get('symbol')
        bought_price = float(request.form.get('bought_price'))
        quantity = float(request.form.get('quantity'))
        target_price = float(request.form.get('target_price')) if request.form.get('target_price') else None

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
            last_alert_time=0.0
        )
        db.session.add(stock)
        db.session.commit()
        return redirect(url_for('index'))

    return render_template('add_stock.html')


# ------------ Edit Stock ------------ #
@app.route('/edit/<int:stock_id>', methods=['GET', 'POST'])
def edit_stock(stock_id):
    """Edit an existing stock."""
    stock = Stock.query.get_or_404(stock_id)

    if request.method == 'POST':
        stock.symbol = request.form.get('symbol')
        stock.bought_price = float(request.form.get('bought_price'))
        stock.quantity = float(request.form.get('quantity'))
        stock.target_price = float(request.form.get('target_price')) if request.form.get('target_price') else None
        stock.last_alert_time = 0.0  # reset timer

        # Refresh stock info
        yf_symbol = stock.symbol if stock.symbol.endswith('.NS') else stock.symbol + '.NS'
        try:
            data = yf.Ticker(yf_symbol).fast_info
            stock.full_name = data.get('longName') or data.get('shortName') or stock.symbol
            stock.current_price = data.get('lastPrice') or data.get('regularMarketPrice')

            if stock.current_price:
                stock.current_price = round(stock.current_price, 2)

                # Re-check alerts immediately
                if stock.target_price and stock.current_price >= stock.target_price:
                    send_discord_alert(stock)
                    stock.last_alert_time = time.time()
                elif stock.current_price == stock.bought_price:
                    send_discord_null(stock)
                    stock.last_alert_time = time.time()

        except Exception as e:
            print(f"[!] Error checking alerts after edit for {stock.symbol}: {e}")
            stock.full_name = stock.symbol  # fallback

        db.session.commit()
        return redirect(url_for('index'))

    return render_template('edit_stock.html', stock=stock)


# ------------ Delete Stock ------------ #
@app.route('/delete/<int:stock_id>', methods=['GET', 'POST'])
def delete_stock(stock_id):
    """Delete a stock from the tracker."""
    stock = Stock.query.get_or_404(stock_id)
    if request.method == 'POST':
        db.session.delete(stock)
        db.session.commit()
        return redirect(url_for('index'))
    return render_template('delete_stock.html', stock=stock)


# ------------ Preview Stock ------------ #
@app.route('/preview/<symbol>')
def preview_stock(symbol):
    """Preview live stock data (JSON)."""
    data = fetch_nse_stock(symbol)
    return data if data else {"error": "Stock data not found"}, 404


# ------------ Run App ------------ #
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True, host='0.0.0.0', port=8080)
