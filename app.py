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
# The secret key is essential for securing sessions and should be kept confidential.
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
        """Hashes the password and sets the password_hash."""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        """Checks if the provided password matches the stored hash."""
        return check_password_hash(self.password_hash, password)


class Product:
    """Represents a product in the store."""

    def __init__(self, id, name, price, description, image_url):
        self.id = id
        self.name = name
        self.price = price
        self.description = description
        self.image_url = image_url


# A dummy product catalog with real images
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
    """Loads a user from the database given their ID."""
    return User.query.get(int(user_id))


# --- NEW: Before Request Handler ---
@app.before_request
def calculate_cart_items():
    """Calculates the total number of items in the cart and makes it available to all templates."""
    cart = session.get('cart', {})
    total_items = sum(item['quantity'] for item in cart.values())
    g.cart_item_count = total_items


# --- Routes ---
@app.route('/')
def index():
    """Renders the main product page."""
    return render_template('index.html', products=products_catalog.values())


@app.route('/product/<int:product_id>')
def product_detail(product_id):
    """Renders a single product's detail page."""
    product = products_catalog.get(product_id)
    if not product:
        flash('Product not found.', 'danger')
        return redirect(url_for('index'))
    return render_template('product_detail.html', product=product)


@app.route('/add_to_cart/<int:product_id>')
def add_to_cart(product_id):
    """Adds a product to the user's cart in the session."""
    product = products_catalog.get(product_id)
    if not product:
        flash('Product not found.', 'danger')
        return redirect(url_for('index'))

    # Initialize cart in session if it doesn't exist
    if 'cart' not in session:
        session['cart'] = {}

    # Add or update the product quantity in the cart
    if str(product_id) in session['cart']:
        session['cart'][str(product_id)]['quantity'] += 1
    else:
        session['cart'][str(product_id)] = {
            'name': product.name,
            'price': product.price,
            'quantity': 1,
            'image_url': product.image_url
        }

    # Flash a message to the user
    flash(f'Added {product.name} to your cart!', 'success')
    return redirect(url_for('index'))


@app.route('/api/update_cart_quantity/<int:product_id>', methods=['POST'])
def update_cart_quantity(product_id):
    """
    API endpoint to update the quantity of a product in the cart.
    This is called via AJAX from the cart page.
    """
    if 'cart' not in session or str(product_id) not in session['cart']:
        return jsonify({'error': 'Item not in cart'}), 404

    data = request.json
    action = data.get('action')
    cart_item = session['cart'][str(product_id)]

    if action == 'increase':
        cart_item['quantity'] += 1
    elif action == 'decrease':
        cart_item['quantity'] -= 1
        if cart_item['quantity'] <= 0:
            del session['cart'][str(product_id)]
    elif action == 'remove':
        del session['cart'][str(product_id)]
    else:
        return jsonify({'error': 'Invalid action'}), 400

    # Ensure the session is updated
    session.modified = True

    # Recalculate the total
    total = sum(item['price'] * item['quantity'] for item in session.get('cart', {}).values())

    # Return updated info as JSON
    response_data = {
        'new_quantity': session['cart'][str(product_id)]['quantity'] if str(product_id) in session['cart'] else 0,
        'new_item_total': session['cart'][str(product_id)]['price'] * session['cart'][str(product_id)][
            'quantity'] if str(product_id) in session['cart'] else 0,
        'new_total': total
    }
    return jsonify(response_data)


@app.route('/cart')
def cart():
    """Renders the shopping cart page."""
    cart_items = session.get('cart', {})
    total = sum(item['price'] * item['quantity'] for item in cart_items.values())
    return render_template('cart.html', cart_items=cart_items, total=total, paypal_client_id=PAYPAL_CLIENT_ID)


@app.route('/login', methods=['GET', 'POST'])
def login():
    """Handles user login."""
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
    """Handles user registration."""
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')

        # Check if the username already exists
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
    """Logs out the current user."""
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('index'))


@app.route('/create-paypal-order', methods=['POST'])
@login_required
def create_paypal_order():
    """Creates a PayPal order from the cart items."""
    cart = session.get('cart', {})
    if not cart:
        return jsonify({'error': 'Cart is empty.'}), 400

    # Get a PayPal access token
    auth_response = requests.post(
        f"{PAYPAL_BASE_URL}/v1/oauth2/token",
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        auth=(PAYPAL_CLIENT_ID, PAYPAL_SECRET),
        data={'grant_type': 'client_credentials'}
    )
    if auth_response.status_code != 200:
        return jsonify({'error': 'Failed to get PayPal access token.'}), 500
    access_token = auth_response.json()['access_token']

    # Prepare order details for PayPal
    total_amount = sum(item['price'] * item['quantity'] for item in cart.values())

    # Convert total from cents to dollars for PayPal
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

    # Create the order with PayPal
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
    """Captures the funds for a PayPal order."""
    order_id = request.json.get('order_id')
    if not order_id:
        return jsonify({'error': 'Order ID missing.'}), 400

    # Get a PayPal access token
    auth_response = requests.post(
        f"{PAYPAL_BASE_URL}/v1/oauth2/token",
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        auth=(PAYPAL_CLIENT_ID, PAYPAL_SECRET),
        data={'grant_type': 'client_credentials'}
    )
    if auth_response.status_code != 200:
        return jsonify({'error': 'Failed to get PayPal access token.'}), 500
    access_token = auth_response.json()['access_token']

    # Capture the order with PayPal
    capture_response = requests.post(
        f"{PAYPAL_BASE_URL}/v2/checkout/orders/{order_id}/capture",
        headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {access_token}'
        }
    )

    if capture_response.status_code != 201:
        return jsonify({'error': 'Failed to capture PayPal order.'}), 500

    # Clear the cart after a successful transaction
    session.pop('cart', None)

    return jsonify({'status': 'success'})


@app.route('/checkout-success')
@login_required
def checkout_success():
    """Renders the success page after a successful checkout."""
    return render_template('success.html')


if __name__ == '__main__':
    with app.app_context():
        # ✅ This ensures tables are created without wiping existing data
        db.create_all()
    app.run(debug=True)
else:
    # ✅ This ensures tables are also created on Render (where __name__ != '__main__')
    with app.app_context():
        db.create_all()

