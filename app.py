import os
import requests
from flask import Flask, render_template, redirect, url_for, session, request, flash, jsonify, g
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin, login_user, LoginManager, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# --- Configuration ---
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'your-super-secret-key')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///site.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# PayPal API credentials
PAYPAL_CLIENT_ID = os.environ.get('PAYPAL_CLIENT_ID')
PAYPAL_SECRET = os.environ.get('PAYPAL_SECRET')
PAYPAL_BASE_URL = "https://api-m.sandbox.paypal.com"  # Use "https://api-m.paypal.com" for production

db = SQLAlchemy(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'


# --- Models ---
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class CartItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    product_id = db.Column(db.Integer, nullable=False)
    quantity = db.Column(db.Integer, default=1)


class Product:
    def __init__(self, id, name, price, description, image_url):
        self.id = id
        self.name = name
        self.price = price
        self.description = description
        self.image_url = image_url


# Dummy product catalog
products_catalog = {
    1: Product(1, "The Wait But Why Book", 2500, "The book version of a popular blog post.",
               "https://placehold.co/400x400/29B6F6/FFFFFF?text=Wait+But+Why+Book"),
    2: Product(2, "Neuron Drawing Print", 4000, "A detailed print of a neuron.",
               "https://placehold.co/400x400/FF4081/FFFFFF?text=Neuron+Print"),
    3: Product(3, "Tim Urban T-Shirt", 2000, "A stylish T-shirt with a thought-provoking design.",
               "https://placehold.co/400x400/9C27B0/FFFFFF?text=Tim+Urban+T-Shirt"),
    4: Product(4, "Procrastination Poster", 1500, "A visual guide to the procrastination monkey.",
               "https://placehold.co/400x400/FFC107/000000?text=Procrastination+Poster"),
}


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# --- Before Request Handler ---
@app.before_request
def calculate_cart_items():
    """Show total items in navbar"""
    if current_user.is_authenticated:
        total_items = sum(item.quantity for item in CartItem.query.filter_by(user_id=current_user.id).all())
        g.cart_item_count = total_items
    else:
        g.cart_item_count = 0


# --- Routes ---
@app.route('/')
def index():
    return render_template('index.html', products=products_catalog.values())


@app.route('/product/<int:product_id>')
def product_detail(product_id):
    product = products_catalog.get(product_id)
    if not product:
        flash('Product not found.', 'danger')
        return redirect(url_for('index'))
    return render_template('product_detail.html', product=product)


@app.route('/add_to_cart/<int:product_id>')
@login_required
def add_to_cart(product_id):
    product = products_catalog.get(product_id)
    if not product:
        flash('Product not found.', 'danger')
        return redirect(url_for('index'))

    cart_item = CartItem.query.filter_by(user_id=current_user.id, product_id=product_id).first()
    if cart_item:
        cart_item.quantity += 1
    else:
        cart_item = CartItem(user_id=current_user.id, product_id=product_id, quantity=1)
        db.session.add(cart_item)
    db.session.commit()

    flash(f'Added {product.name} to your cart!', 'success')
    return redirect(url_for('index'))


@app.route('/api/update_cart_quantity/<int:product_id>', methods=['POST'])
@login_required
def update_cart_quantity(product_id):
    data = request.json
    action = data.get('action')

    cart_item = CartItem.query.filter_by(user_id=current_user.id, product_id=product_id).first()
    if not cart_item:
        return jsonify({'error': 'Item not in cart'}), 404

    if action == 'increase':
        cart_item.quantity += 1
    elif action == 'decrease':
        cart_item.quantity -= 1
        if cart_item.quantity <= 0:
            db.session.delete(cart_item)
    elif action == 'remove':
        db.session.delete(cart_item)
    else:
        return jsonify({'error': 'Invalid action'}), 400

    db.session.commit()

    # Recalculate totals
    items = CartItem.query.filter_by(user_id=current_user.id).all()
    total = sum(products_catalog[i.product_id].price * i.quantity for i in items)

    response_data = {
        'new_quantity': cart_item.quantity if cart_item in db.session else 0,
        'new_item_total': products_catalog[product_id].price * cart_item.quantity if cart_item in db.session else 0,
        'new_total': total
    }
    return jsonify(response_data)


@app.route('/cart')
@login_required
def cart():
    items = CartItem.query.filter_by(user_id=current_user.id).all()
    cart_items = {}
    total = 0
    for i in items:
        product = products_catalog.get(i.product_id)
        if product:
            subtotal = product.price * i.quantity
            total += subtotal
            cart_items[i.product_id] = {
                'name': product.name,
                'price': product.price,
                'quantity': i.quantity,
                'image_url': product.image_url,
                'subtotal': subtotal
            }
    return render_template('cart.html', cart_items=cart_items, total=total, paypal_client_id=PAYPAL_CLIENT_ID)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(username=username).first()

        if user and user.check_password(password):
            login_user(user)
            flash('Logged in successfully!', 'success')
            return redirect(url_for('index'))
        else:
            flash('Invalid username or password.', 'danger')
            return render_template('login.html')

    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')

        if User.query.filter_by(username=username).first():
            flash('Username already exists. Please choose a different one.', 'danger')
            return render_template('register.html')

        new_user = User(username=username)
        new_user.set_password(password)
        db.session.add(new_user)
        db.session.commit()
        flash('Registration successful! You can now log in.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('index'))


@app.route('/create-paypal-order', methods=['POST'])
@login_required
def create_paypal_order():
    items = CartItem.query.filter_by(user_id=current_user.id).all()
    if not items:
        return jsonify({'error': 'Cart is empty.'}), 400

    auth_response = requests.post(
        f"{PAYPAL_BASE_URL}/v1/oauth2/token",
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        auth=(PAYPAL_CLIENT_ID, PAYPAL_SECRET),
        data={'grant_type': 'client_credentials'}
    )
    if auth_response.status_code != 200:
        return jsonify({'error': 'Failed to get PayPal access token.'}), 500
    access_token = auth_response.json()['access_token']

    total_amount = sum(products_catalog[i.product_id].price * i.quantity for i in items)
    total_in_dollars = round(total_amount / 100, 2)

    order_data = {
        'intent': 'CAPTURE',
        'purchase_units': [{
            'amount': {
                'currency_code': 'USD',
                'value': str(total_in_dollars)
            }
        }]
    }

    order_response = requests.post(
        f"{PAYPAL_BASE_URL}/v2/checkout/orders",
        headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {access_token}'
        },
        json=order_data
    )
    if order_response.status_code != 201:
        return jsonify({'error': 'Failed to create PayPal order.'}), 500

    order_id = order_response.json()['id']
    return jsonify({'id': order_id})


@app.route('/capture-paypal-order', methods=['POST'])
@login_required
def capture_paypal_order():
    order_id = request.json.get('order_id')
    if not order_id:
        return jsonify({'error': 'Order ID missing.'}), 400

    auth_response = requests.post(
        f"{PAYPAL_BASE_URL}/v1/oauth2/token",
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        auth=(PAYPAL_CLIENT_ID, PAYPAL_SECRET),
        data={'grant_type': 'client_credentials'}
    )
    if auth_response.status_code != 200:
        return jsonify({'error': 'Failed to get PayPal access token.'}), 500
    access_token = auth_response.json()['access_token']

    capture_response = requests.post(
        f"{PAYPAL_BASE_URL}/v2/checkout/orders/{order_id}/capture",
        headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {access_token}'
        }
    )

    if capture_response.status_code != 201:
        return jsonify({'error': 'Failed to capture PayPal order.'}), 500

    # Clear the cart for this user
    CartItem.query.filter_by(user_id=current_user.id).delete()
    db.session.commit()

    return jsonify({'status': 'success'})


@app.route('/checkout-success')
@login_required
def checkout_success():
    return render_template('success.html')


if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)
else:
    with app.app_context():
        db.create_all()
