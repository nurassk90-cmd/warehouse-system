from flask import Flask, render_template, request, jsonify, redirect, url_for, session, flash
import sqlite3
import os
import uuid
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash
import functools

from pathlib import Path

app = Flask(__name__)
app.secret_key = 'your-secret-key-change-in-production'

# 获取项目根目录
BASE_DIR = Path(__file__).parent.absolute()

# 判断是否是Vercel环境
if os.environ.get('VERCEL'):
    # Vercel环境：使用临时路径
    app.config['UPLOAD_FOLDER'] = '/tmp/uploads'  # 尝试用这个路径
    app.config['DATABASE'] = '/tmp/database.db'
else:
    # 本地环境：使用正常路径
    app.config['UPLOAD_FOLDER'] = str(BASE_DIR / 'static' / 'uploads')
    app.config['DATABASE'] = str(BASE_DIR / 'database.db')

app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB限制

# =============== 这里是关键：创建文件夹 ===============
try:
    # 尝试创建上传文件夹
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    print(f"✅ 上传文件夹: {app.config['UPLOAD_FOLDER']}")
except Exception as e:
    print(f"⚠️  无法创建上传文件夹 {app.config['UPLOAD_FOLDER']}: {e}")
    # 如果创建失败，使用 /tmp 目录
    app.config['UPLOAD_FOLDER'] = '/tmp'
    print(f"📁 改用临时目录: {app.config['UPLOAD_FOLDER']}")
# ==================================================

if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'])


def init_database():
    conn = get_db_connection()
    c = conn.cursor()

    # 只创建表，不创建默认用户
    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            email TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_admin BOOLEAN DEFAULT 0
        )
    ''')

    # 物品表（添加created_by字段）
    c.execute('''
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            quantity INTEGER DEFAULT 0,
            image_url TEXT,
            created_by INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (created_by) REFERENCES users (id)
        )
    ''')

    # 交易记录表（添加user_id字段）
    c.execute('''
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER,
            user_id INTEGER,
            type TEXT,
            amount INTEGER,
            note TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (item_id) REFERENCES items (id),
            FOREIGN KEY (user_id) REFERENCES users (id)
        )
    ''')

    conn.commit()
    conn.close()
    print("✅ 数据库表创建完成")


# =============== 在 init_database() 函数后面添加 ===============
def get_db_connection():
    """获取数据库连接（适配云端）"""
    try:
        conn = sqlite3.connect(app.config['DATABASE'])
    except:
        # 如果无法连接文件数据库，使用内存数据库
        conn = sqlite3.connect(':memory:')

    conn.row_factory = sqlite3.Row
    return conn

# 登录检查装饰器
def login_required(f):
    @functools.wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

# 获取当前用户信息
def get_current_user():
    if 'user_id' in session:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        c = conn.cursor()
        c.execute("SELECT id, username, email, is_admin FROM users WHERE id = ?", (session['user_id'],))
        user = c.fetchone()
        conn.close()
        return dict(user) if user else None
    return None

# 检查是否需要设置
def check_if_setup_needed():
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM users")
    user_count = c.fetchone()[0]
    conn.close()
    return user_count == 0

#添加 setup 路由
@app.route('/setup', methods=['GET', 'POST'])
def setup():
    """首次设置页面 - 创建管理员账户"""
    # 如果已有用户，重定向到登录页
    if not check_if_setup_needed():
        return redirect(url_for('login'))

    if request.method == 'GET':
        return render_template('setup.html')

    # POST请求：处理设置
    username = request.form.get('username', '').strip()
    email = request.form.get('email', '').strip()
    password = request.form.get('password', '')
    confirm_password = request.form.get('confirm_password', '')

    # 简单验证
    if len(username) < 3:
        return render_template('setup.html', error='用户名至少需要3位')

    if len(password) < 6:
        return render_template('setup.html', error='密码至少需要6位')

    if password != confirm_password:
        return render_template('setup.html', error='两次输入的密码不一致')

    # 创建管理员账户
    conn = get_db_connection()
    c = conn.cursor()

    # 检查用户名是否已存在
    c.execute("SELECT COUNT(*) FROM users WHERE username = ?", (username,))
    if c.fetchone()[0] > 0:
        conn.close()
        return render_template('setup.html', error='用户名已存在')

    # 插入用户
    password_hash = generate_password_hash(password)
    if not email:
        email = f"{username}@example.com"

    try:
        c.execute('''
            INSERT INTO users (username, password_hash, email, is_admin)
            VALUES (?, ?, ?, ?)
        ''', (username, password_hash, email, 1))

        user_id = c.lastrowid

        conn.commit()
        conn.close()

        # 自动登录
        session['user_id'] = user_id
        session['username'] = username
        session['is_admin'] = True

        flash(f'✅ 管理员账户 {username} 创建成功！', 'success')
        return redirect(url_for('index'))

    except Exception as e:
        conn.close()
        return render_template('setup.html', error=f'创建失败: {str(e)}')

#添加登录相关路由：
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'GET':
        # 如果已登录，重定向到主页
        if 'user_id' in session:
            return redirect(url_for('index'))
        return render_template('login.html')

    # POST请求：处理登录
    username = request.form.get('username')
    password = request.form.get('password')

    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    c.execute("SELECT * FROM users WHERE username = ?", (username,))
    user = c.fetchone()
    conn.close()

    if user and check_password_hash(user['password_hash'], password):
        # 登录成功
        session['user_id'] = user['id']
        session['username'] = user['username']
        session['is_admin'] = bool(user['is_admin'])

        flash('登录成功！', 'success')
        return redirect(url_for('index'))
    else:
        flash('用户名或密码错误', 'error')
        return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('已退出登录', 'info')
    return redirect(url_for('login'))


@app.route('/')
def index():
    """主页 - 添加自动跳转逻辑"""
    # 检查是否需要设置
    if check_if_setup_needed():
        return redirect(url_for('setup'))

    # 检查是否已登录
    if 'user_id' not in session:
        return redirect(url_for('login'))

    # 已登录，显示主页
    user = get_current_user()
    return render_template('index.html', user=user)
# --- 这里开始是新添加的 API 接口 ---

@app.route('/api/items', methods=['GET'])
@login_required
def get_items():
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    category = request.args.get('category', 'all')
    if category != 'all':
        c.execute("SELECT * FROM items WHERE category = ? ORDER BY id DESC", (category,))
    else:
        c.execute("SELECT * FROM items ORDER BY id DESC")
    items = [dict(row) for row in c.fetchall()]
    conn.close()
    return jsonify(items)


@app.route('/api/items', methods=['POST'])
@login_required
def add_item():
    try:
        user_id = session.get('user_id')  # 获取当前用户ID
        name = request.form['name']
        category = request.form['category']
        quantity = int(request.form['quantity'])

        # =============== 修复图片上传部分 ===============
        image_url = None
        if 'image' in request.files:
            file = request.files['image']
            if file.filename != '':
                # 生成唯一文件名
                filename = str(uuid.uuid4()) + os.path.splitext(file.filename)[1]
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(filepath)

                # 云端路径处理
                if os.environ.get('VERCEL'):
                    image_url = f'/tmp/uploads/{filename}'
                else:
                    image_url = f'static/uploads/{filename}'
        # =============== 修复结束 ===============

        conn = get_db_connection()
        c = conn.cursor()

        # 添加 created_by 字段
        c.execute('''
            INSERT INTO items (name, category, quantity, image_url, created_by)
            VALUES (?, ?, ?, ?, ?)
        ''', (name, category, quantity, image_url, user_id))

        item_id = c.lastrowid

        # 记录入库操作，添加user_id
        if quantity > 0:
            c.execute('''
                INSERT INTO transactions (item_id, user_id, type, amount, note)
                VALUES (?, ?, ?, ?, ?)
            ''', (item_id, user_id, 'in', quantity, '初始入库'))

        conn.commit()
        conn.close()

        return jsonify({'success': True, 'message': '物品添加成功'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 400


@app.route('/api/items/<int:item_id>/quantity', methods=['POST'])
@login_required
def update_item_quantity(item_id):
    """更新物品数量（入库/出库）"""
    try:
        data = request.json
        operation = data.get('operation')  # 'in' 或 'out'
        amount = int(data.get('amount', 1))
        note = data.get('note', '')

        conn = get_db_connection()
        c = conn.cursor()

        # 获取当前库存
        c.execute("SELECT quantity FROM items WHERE id = ?", (item_id,))
        current_qty = c.fetchone()[0]

        new_qty = current_qty

        if operation == 'in':
            new_qty = current_qty + amount
        elif operation == 'out':
            if current_qty < amount:
                return jsonify({'success': False, 'message': '库存不足'}), 400
            new_qty = current_qty - amount

        # 更新库存
        c.execute("UPDATE items SET quantity = ? WHERE id = ?", (new_qty, item_id))

        # 记录操作
        c.execute('''
            INSERT INTO transactions (item_id, type, amount, note)
            VALUES (?, ?, ?, ?)
        ''', (item_id, operation, amount, note))

        conn.commit()
        conn.close()

        return jsonify({'success': True, 'new_quantity': new_qty})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 400


@app.route('/api/items/<int:item_id>', methods=['DELETE'])
@login_required
def delete_item(item_id):
    """删除物品"""
    try:
        conn = get_db_connection()
        c = conn.cursor()

        # 先删除相关记录
        c.execute("DELETE FROM transactions WHERE item_id = ?", (item_id,))
        c.execute("DELETE FROM items WHERE id = ?", (item_id,))

        conn.commit()
        conn.close()

        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 400


@app.route('/api/transactions')
@login_required
def get_transactions():
    """获取所有出入库记录"""
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    c.execute('''
        SELECT t.*, i.name as item_name 
        FROM transactions t
        LEFT JOIN items i ON t.item_id = i.id
        ORDER BY t.created_at DESC
    ''')

    transactions = [dict(row) for row in c.fetchall()]
    conn.close()

    return jsonify(transactions)


@app.route('/api/stats')
@login_required
def get_stats():
    """获取统计数据"""
    conn = get_db_connection()
    c = conn.cursor()

    # 总物品数
    c.execute("SELECT COUNT(*) FROM items")
    total_items = c.fetchone()[0]

    # 总库存量
    c.execute("SELECT SUM(quantity) FROM items")
    total_quantity = c.fetchone()[0] or 0

    # 分类数
    c.execute("SELECT COUNT(DISTINCT category) FROM items")
    category_count = c.fetchone()[0]

    # 操作记录数
    c.execute("SELECT COUNT(*) FROM transactions")
    transaction_count = c.fetchone()[0]

    conn.close()

    return jsonify({
        'total_items': total_items,
        'total_quantity': total_quantity,
        'category_count': category_count,
        'transaction_count': transaction_count
    })


# 简单搜索API
@app.route('/api/search')
@login_required
def search_items():
    """简单关键词搜索"""
    keyword = request.args.get('keyword', '').strip()

    if not keyword:
        return jsonify([])

    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    # 使用LIKE进行模糊搜索
    search_pattern = f'%{keyword}%'
    c.execute('''
        SELECT * FROM items 
        WHERE name LIKE ? OR category LIKE ?
        ORDER BY id DESC
    ''', (search_pattern, search_pattern))

    items = [dict(row) for row in c.fetchall()]
    conn.close()

    return jsonify(items)


# 高级搜索API
@app.route('/api/advanced_search')
@login_required
def advanced_search():
    """高级搜索"""
    # 获取搜索参数
    name = request.args.get('name', '').strip()
    category = request.args.get('category', '').strip()
    min_quantity = request.args.get('min_quantity', type=int)
    max_quantity = request.args.get('max_quantity', type=int)
    low_stock = request.args.get('low_stock') == 'on'
    sort_by = request.args.get('sort_by', 'id DESC')

    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    # 构建SQL查询
    query = "SELECT * FROM items WHERE 1=1"
    params = []

    if name:
        query += " AND name LIKE ?"
        params.append(f'%{name}%')

    if category:
        query += " AND category = ?"
        params.append(category)

    if min_quantity is not None:
        query += " AND quantity >= ?"
        params.append(min_quantity)

    if max_quantity is not None:
        query += " AND quantity <= ?"
        params.append(max_quantity)

    if low_stock:
        query += " AND quantity < 10"

    # 添加排序
    if sort_by:
        query += f" ORDER BY {sort_by}"

    c.execute(query, params)
    items = [dict(row) for row in c.fetchall()]
    conn.close()

    return jsonify(items)


# 添加一个快速搜索API（用于统计）
@app.route('/api/quick_stats')
@login_required
def quick_stats():
    """快速统计信息"""
    conn = get_db_connection()
    c = conn.cursor()

    # 低库存物品数量
    c.execute("SELECT COUNT(*) FROM items WHERE quantity < 10")
    low_stock_count = c.fetchone()[0]

    # 分类统计
    c.execute("SELECT category, COUNT(*) as count FROM items GROUP BY category")
    category_stats = dict(c.fetchall())

    # 最近添加的物品
    c.execute("SELECT name, quantity FROM items ORDER BY id DESC LIMIT 5")
    recent_items = c.fetchall()

    conn.close()

    return jsonify({
        'low_stock_count': low_stock_count,
        'category_stats': category_stats,
        'recent_items': recent_items
    })
if __name__ == '__main__':
    # 本地运行
    init_database()
    app.run(debug=True, port=5000, host='0.0.0.0')  # 添加 host='0.0.0.0'
else:
    # Vercel云端运行
    init_database()