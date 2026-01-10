#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据库初始化脚本
用于创建数据库表和初始数据
"""

import sqlite3
from werkzeug.security import generate_password_hash

DATABASE = 'wheels.db'

def init_database():
    """初始化数据库"""
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    
    # 创建用户表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            email TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # 创建wheel表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS wheel (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            wheel_id TEXT NOT NULL,
            first_name TEXT,
            surname TEXT,
            date TEXT,
            raw_data JSON,
            status TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # 创建measurements表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS measurements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            wheel_id TEXT NOT NULL,
            name TEXT,
            value TEXT,
            unit TEXT,
            lower_limit TEXT,
            upper_limit TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # 检查并添加缺失的字段（用于已存在的数据库）
    try:
        cursor.execute("ALTER TABLE measurements ADD COLUMN lower_limit TEXT")
    except sqlite3.OperationalError:
        pass  # 字段已存在
    
    try:
        cursor.execute("ALTER TABLE measurements ADD COLUMN upper_limit TEXT")
    except sqlite3.OperationalError:
        pass  # 字段已存在

    try:
        cursor.execute("ALTER TABLE measurements ADD COLUMN nominal_value TEXT")
    except sqlite3.OperationalError:
        pass

    try:
        cursor.execute("ALTER TABLE wheel ADD COLUMN file_path TEXT")
    except sqlite3.OperationalError:
        pass
    
    # 创建默认管理员账号（可选）
    default_username = 'admin'
    default_password = 'admin123'
    
    # 检查是否已存在
    cursor.execute('SELECT id FROM users WHERE username = ?', (default_username,))
    if not cursor.fetchone():
        # 显式使用 PBKDF2 以兼容缺少 scrypt 的 Python 构建
        password_hash = generate_password_hash(default_password, method='pbkdf2:sha256')
        cursor.execute(
            'INSERT INTO users (username, password, email) VALUES (?, ?, ?)',
            (default_username, password_hash, 'admin@example.com')
        )
        print(f"已创建默认管理员账号: {default_username} / {default_password}")
    
    conn.commit()
    conn.close()
    print(f"数据库 {DATABASE} 初始化完成！")

if __name__ == '__main__':
    init_database()

