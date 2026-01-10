import os
import threading
import time
import datetime
import json
import hashlib
from functools import wraps
from math import ceil
# 导入所需的 I/O、Zip、Flask 和 send_file 模块
import io 
import zipfile 
import sqlite3
from flask import Flask, render_template, request, redirect, url_for, session, send_file, make_response
from werkzeug.security import generate_password_hash, check_password_hash
from plc_worker import PLCManager

# PDFkit 依赖 (用于模拟 PDF 生成，如果本地未安装 wkhtmltopdf，此处可能需要调整)
try:
    import pdfkit
    
    # === ！！！关键修复：配置 wkhtmltopdf 路径 ！！！===
    # 您的系统找不到 wkhtmltopdf.exe。请务必将以下路径替换为您系统中 
    # wkhtmltopdf.exe/wkhtmltopdf 文件的准确路径。
    # 
    # ----------------------------------------------------------------------------------
    # 【Windows 用户】请取消注释下面这行，并修改路径：
    # path_wkhtmltopdf = r'C:\Program Files\wkhtmltopdf\bin\wkhtmltopdf.exe'
    
    # 【Linux/Mac 用户】如果您已通过包管理器安装到系统 PATH 中，请使用 None：
    path_wkhtmltopdf = None 
    # ----------------------------------------------------------------------------------
    # 如果您使用的是 Windows 但没有设置上面的路径，且 wkhtmltopdf 不在系统 PATH 中，就会报错。
    # 
    # ！！！如果您已找到 wkhtmltopdf.exe 的绝对路径，请务必在这里设置它！！！
    
    if path_wkhtmltopdf:
        config = pdfkit.configuration(wkhtmltopdf=path_wkhtmltopdf)
        print(f"PDFkit initialized with explicit path: {path_wkhtmltopdf}")
    else:
        config = None # 依赖系统PATH
        print("PDFkit initialized, relying on System PATH.")
        
    PDF_ENABLED = True

except ImportError:
    print("Warning: pdfkit not installed. PDF generation disabled.")
    PDF_ENABLED = False
except OSError as e:
    # 如果路径配置错误或 wkhtmltopdf 确实找不到
    print(f"ERROR: wkhtmltopdf execution failed. PDF generation disabled.")
    print(f"请检查 app.py 中 path_wkhtmltopdf 变量的设置是否准确，或确认已安装 wkhtmltopdf。")
    print(f"Original Error: {e}")
    PDF_ENABLED = False


# --- 应用程序设置 ---
app = Flask(__name__)
# 注意：在实际项目中，SECRET_KEY 必须是复杂且保密的
app.secret_key = 'your_secret_key_for_session_management' 
ADMIN_PASSWORD = "Gudel_Germany" # 级别 2 管理员密码
PER_PAGE = 10 # 每页显示的数据条数
DATABASE = 'wheels.db' # 数据库

# 新增全局变量用于归档和状态
ARCHIVE_ROOT = 'simulated_archive'
LAST_ARCHIVE_TIME = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
CURRENT_YEAR = datetime.datetime.now().year # 用于 footer

# 确保模拟归档目录存在
os.makedirs(ARCHIVE_ROOT, exist_ok=True)

# --- 辅助函数：图片路径处理 ---
def convert_image_paths_for_browser(html_content):
    """将 HTML 中的相对路径转换为浏览器可访问的路径"""
    import re
    
    def replace_path(match):
        quote_char = match.group(1)  # 引号类型 (" 或 ')
        relative_path = match.group(2)  # 图片路径
        
        # 如果路径已经是绝对路径或 http/https，不处理
        if relative_path.startswith(('http://', 'https://', 'file://', '/')):
            return match.group(0)
        
        # 将 static/ 转换为 /static/（Flask 静态文件路径）
        if relative_path.startswith('static/'):
            flask_path = '/' + relative_path
            return f'src={quote_char}{flask_path}{quote_char}'
        # images/ 路径保持不变（在 templates 目录下）
        elif relative_path.startswith('images/'):
            # 对于浏览器预览，images 路径需要转换为静态文件路径或保持相对路径
            # 这里我们保持原样，因为可能通过其他方式处理
            return match.group(0)
        
        return match.group(0)
    
    # 替换所有图片路径
    html_content = re.sub(r'src=(["\'])(static/[^"\']+)', replace_path, html_content)
    
    return html_content

def convert_image_paths_for_pdf(html_content):
    """将 HTML 中的相对图片路径转换为绝对路径，以便 wkhtmltopdf 能够访问"""
    import re
    from urllib.parse import quote, urljoin
    
    base_dir = os.path.dirname(os.path.abspath(__file__))
    
    # 匹配 src="images/..." 或 src='images/...' 格式
    def replace_path(match):
        quote_char = match.group(1)  # 引号类型 (" 或 ')
        relative_path = match.group(2)  # 图片路径
        
        # 如果路径已经是绝对路径或 http/https/file://，不处理
        if relative_path.startswith(('http://', 'https://', 'file://')):
            return match.group(0)
        
        # 处理以 / 开头的路径（如 /static/...）
        if relative_path.startswith('/static/'):
            # 移除开头的 /，然后构建绝对路径
            relative_path = relative_path[1:]  # 移除开头的 /
            abs_path = os.path.join(base_dir, relative_path)
        elif relative_path.startswith('static/'):
            # 图片在 static/ 目录
            abs_path = os.path.join(base_dir, relative_path)
        elif relative_path.startswith('images/'):
            # 图片在 templates/images/ 目录
            abs_path = os.path.join(base_dir, 'templates', relative_path)
        else:
            # 其他情况，尝试在 templates 目录下查找
            abs_path = os.path.join(base_dir, 'templates', relative_path)
        
        # 检查文件是否存在
        if not os.path.exists(abs_path):
            print(f"Warning: Image file not found: {abs_path}")
            return match.group(0)  # 返回原始路径，让 wkhtmltopdf 处理错误
        
        # 转换为 file:// URL 格式
        # 在 Mac/Linux 上，file:// 需要三个斜杠：file:///
        # 路径需要正确编码（特别是空格等特殊字符）
        abs_path_normalized = abs_path.replace('\\', '/')
        
        # 确保路径以 / 开头（绝对路径）
        if not abs_path_normalized.startswith('/'):
            abs_path_normalized = '/' + abs_path_normalized
        
        # URL 编码路径（但保留斜杠）
        # 将路径分割成部分，编码每个部分，然后重新组合
        path_parts = abs_path_normalized.split('/')
        encoded_parts = [quote(part, safe='') for part in path_parts if part]
        encoded_path = '/' + '/'.join(encoded_parts)
        
        # 构建 file:// URL（Mac/Linux 使用 file:///，注意是三个斜杠）
        # file:/// 后面直接跟绝对路径（已编码）
        file_url = 'file://' + encoded_path
        return f'src={quote_char}{file_url}{quote_char}'
    
    # 替换所有图片路径（包括 /static/ 和 static/ 和 images/）
    html_content = re.sub(r'src=(["\'])(/static/[^"\']+)', replace_path, html_content)
    html_content = re.sub(r'src=(["\'])(static/[^"\']+)', replace_path, html_content)
    html_content = re.sub(r'src=(["\'])(images/[^"\']+)', replace_path, html_content)
    
    return html_content

# --- 辅助函数：身份验证 ---
def admin_auth_required(f):
    """用于需要管理员权限的路由装饰器"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('logged_in'):
            # 记录请求的 URL，以便登录后重定向
            return redirect(url_for('login', next=request.url))
        return f(*args, **kwargs)
    return decorated_function

# --- 模拟数据 (Simulated Data) ---
def get_system_status():
    """模拟获取系统状态，确保 System_Time 是实时时间字符串"""
    global LAST_ARCHIVE_TIME
    
    # 确保返回的是一个可解析的实时时间字符串
    current_time_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    status = {
        'PLC_Status': "Connected (DB-OK)",
        'Printer_Status': "Online (IP: 192.168.1.100)",
        'System_Time': current_time_str, # <--- 实时时间
        'Free_Memory': "78% (Warning)", # 模拟警告状态
        'Last_Archive_Time': LAST_ARCHIVE_TIME
    }
    return status

# 后台采集：上升沿触发
def plc_polling_loop():
    with app.app_context():
        plc = PLCManager()
        while True:
            data = plc.fetch_on_rising_edge()
            if data is not None:
                # 打印接收到的原始数据，用于调试（处理集合类型）
                print("=" * 80)
                print(f"[PLC Data Received] {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
                print("-" * 80)
                
                # 确保 data 是字典类型且不是 None
                if data is None or not isinstance(data, dict):
                    print(f"Warning: Data is None or not a dict! Data type: {type(data)}")
                    print(f"Data content: {data}")
                    print("=" * 80)
                    time.sleep(0.1)
                    continue  # 跳过处理
                
                # 创建一个可序列化的数据副本
                printable_data = {}
                try:
                    # 再次检查 data 是否为 None（双重保险）
                    if data is not None and isinstance(data, dict):
                        # 注意：必须使用 data.items() 而不是 data.items（需要括号）
                        for key, value in data.items():
                            if isinstance(value, set):
                                printable_data[key] = list(value)  # 将集合转换为列表
                            else:
                                printable_data[key] = value
                        print(json.dumps(printable_data, indent=2, ensure_ascii=False))
                    else:
                        print(f"Error: Data is None or not dict before items() call")
                except (TypeError, AttributeError) as e:
                    print(f"Error processing data: {e}")
                    print(f"Data type: {type(data)}")
                    print(f"Data: {data}")
                    import traceback
                    traceback.print_exc()
                print("=" * 80)
                
                # 再次确认 data 不是 None 才继续处理
                if data is None:
                    print("Error: Data became None, skipping processing")
                    time.sleep(0.1)
                    continue
                
                try:
                    wheel_id = data.get('wheel_id', '').strip()
                    if not wheel_id:
                        print("Warning: Empty wheel_id, skipping...")
                        time.sleep(0.1)
                        continue
                    
                    # 处理 first_name 和 surname（可能是集合格式，需要提取）
                    first_name = data.get('first_name')
                    if isinstance(first_name, set):
                        first_name = list(first_name)[0] if first_name else None
                    elif isinstance(first_name, str):
                        first_name = first_name.strip() if first_name.strip() else None
                    else:
                        first_name = None
                    
                    surname = data.get('surname')
                    if isinstance(surname, set):
                        surname = list(surname)[0] if surname else None
                    elif isinstance(surname, str):
                        surname = surname.strip() if surname.strip() else None
                    else:
                        surname = None
                    
                    # 处理日期（格式化处理）
                    date_str = data.get('date', '').strip()
                    if date_str:
                        # 如果日期格式是 YYYY/MM/DD，转换为 YYYY-MM-DD
                        if '/' in date_str:
                            date_str = date_str.replace('/', '-')
                    else:
                        date_str = datetime.datetime.now().strftime('%Y-%m-%d')
                    
                    # 组装 wheel 数据
                    wheel_data = {
                        'wheel_id': wheel_id,
                        'first_name': first_name,
                        'surname': surname,
                        'date': date_str,
                        'raw_data': data,  # 保存完整的原始数据
                        'status': 'OK'  # 默认状态，可以根据测量值判断
                    }
                    
                    # 组装 measurements 数据列表
                    measurements_data = []
                    
                    # 胎面直径 (Tread Diameter)
                    if data.get('tread_dia_measured') or data.get('tread_dia_nominal'):
                        measurements_data.append({
                            'wheel_id': wheel_id,
                            'name': 'Tread Diameter',
                            'value': data.get('tread_dia_measured', ''),
                            'unit': 'mm',
                            'lower_limit': '',
                            'upper_limit': '',
                            'nominal_value': data.get('tread_dia_nominal', '')
                        })
                    
                    # 轮辋宽度 (Rim Width)
                    if data.get('rim_width_measured') or data.get('rim_width_nominal'):
                        measurements_data.append({
                            'wheel_id': wheel_id,
                            'name': 'Rim Width',
                            'value': data.get('rim_width_measured', ''),
                            'unit': 'mm',
                            'lower_limit': '',
                            'upper_limit': '',
                            'nominal_value': data.get('rim_width_nominal', '')
                        })
                    
                    # g2_1, g2_2, g2_3
                    for i in [1, 2, 3]:
                        measured_key = f'g2_{i}_measured'
                        nominal_key = f'g2_{i}_nominal'
                        lower_key = f'g2_{i}_lower'
                        upper_key = f'g2_{i}_upper'
                        
                        if data.get(measured_key) or data.get(nominal_key):
                            measurements_data.append({
                                'wheel_id': wheel_id,
                                'name': f'g2-{i}',
                                'value': data.get(measured_key, ''),
                                'unit': 'mm',
                                'lower_limit': data.get(lower_key, ''),
                                'upper_limit': data.get(upper_key, ''),
                                'nominal_value': data.get(nominal_key, '')
                            })
                    
                    # g1_1, g1_2, g1_3
                    for i in [1, 2, 3]:
                        measured_key = f'g1_{i}_measured'
                        nominal_key = f'g1_{i}_nominal'
                        lower_key = f'g1_{i}_lower'
                        upper_key = f'g1_{i}_upper'
                        
                        if data.get(measured_key) or data.get(nominal_key):
                            measurements_data.append({
                                'wheel_id': wheel_id,
                                'name': f'g1-{i}',
                                'value': data.get(measured_key, ''),
                                'unit': 'mm',
                                'lower_limit': data.get(lower_key, ''),
                                'upper_limit': data.get(upper_key, ''),
                                'nominal_value': data.get(nominal_key, '')
                            })
                    
                    # 圆度 (Cylindricity x1)
                    if data.get('cylindricity_x1_measured') or data.get('cylindricity_x1_nominal'):
                        measurements_data.append({
                            'wheel_id': wheel_id,
                            'name': 'Cylindricity x1',
                            'value': data.get('cylindricity_x1_measured', ''),
                            'unit': 'mm',
                            'lower_limit': '',
                            'upper_limit': '',
                            'nominal_value': data.get('cylindricity_x1_nominal', '')
                        })
                    
                    # 不平衡度 (Imbalance)
                    if data.get('inbalance_measured') or data.get('inbalance_nominal'):
                        measurements_data.append({
                            'wheel_id': wheel_id,
                            'name': 'Imbalance',
                            'value': data.get('inbalance_measured', ''),
                            'unit': 'g',
                            'lower_limit': '',
                            'upper_limit': '',
                            'nominal_value': data.get('inbalance_nominal', '')
                        })
                    
                    # 热变形 (Heat)
                    if data.get('heat'):
                        measurements_data.append({
                            'wheel_id': wheel_id,
                            'name': 'Heat',
                            'value': data.get('heat', ''),
                            'unit': '',
                            'lower_limit': '',
                            'upper_limit': ''
                        })
                    
                    # Ta 6 (Nominal) - 保存为value，因为只有nominal值
                    if data.get('ta_6_no'):
                        measurements_data.append({
                            'wheel_id': wheel_id,
                            'name': 'Ta 6',
                            'value': data.get('ta_6_no', ''),
                            'unit': '',
                            'lower_limit': '',
                            'upper_limit': ''
                        })
                    
                    # 批量保存 wheel 数据
                    saved_wheel_count = batch_save_wheels([wheel_data])
                    
                    # 批量保存 measurements 数据
                    if measurements_data:
                        saved_measurement_count = batch_save_measurements(measurements_data)
                        print(f"Record Saved: {wheel_id} (Wheel: {saved_wheel_count}, Measurements: {saved_measurement_count})")
                    else:
                        print(f"Record Saved: {wheel_id} (Wheel: {saved_wheel_count}, Measurements: 0)")
                        
                except Exception as e:
                    print(f"Error saving PLC data: {e}")
                    import traceback
                    traceback.print_exc()
                    
            time.sleep(0.1)

def save_pdf_to_disk(wheel_id, pdf_content):
    """模拟将 PDF 报告保存到归档目录"""
    global LAST_ARCHIVE_TIME
    
    # 使用 wheel_id 中的日期创建模拟路径
    # date_part = wheel_id.split('-')[0]
    date_part = datetime.datetime.now().strftime("%Y%m%d")
    archive_dir = os.path.join(ARCHIVE_ROOT, date_part[:4], date_part[4:6], date_part[6:8])
    os.makedirs(archive_dir, exist_ok=True)
    
    file_path = os.path.join(archive_dir, f"{wheel_id}.pdf")
    # 实际项目中会写入文件，这里只模拟更新时间
    with open(file_path, 'wb') as f:
        f.write(pdf_content)
        
    LAST_ARCHIVE_TIME = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # 更新wheel表的file_path字段
    update_wheel_file_path(wheel_id, file_path)
    print(f"--- Action: PDF simulatedly saved to {file_path}. ---")

def get_simulated_data():
    """生成模拟的已生产车轮数据，采用实际测量关键字"""
    data = []
    # 增加数据量到 45 条，超过 4 页
    base_timestamp = int(time.time()) - 86400 * 45 
    
    for i in range(1, 46):
        timestamp = base_timestamp + i * 1800 # 30分钟间隔
        date_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(timestamp))
        # 保证 ID 的日期部分是 YYYYMMDD 格式
        wheel_id = f"{time.strftime('%Y%m%d', time.localtime(timestamp))}-{i:03d}"
        
        # 模拟实际测量数据 (RR, LR, Conicity)
        rr_val = f"{0.12 + i * 0.002:.3f}"
        lr_val = f"{0.08 + i * 0.001:.3f}"
        conicity_val = f"{0.05 + i * i * 0.000005:.3f}"
        
        # 详细测量数据结构 (用于 preview.html)
        detailed_measurements = [
            # 模拟公差检查逻辑
            {'name': 'Radial Runout (RR)', 'value': rr_val, 'unit': 'mm', 'tolerance': '±0.005', 
             'passed': float(rr_val) <= 0.2 and float(rr_val) >= 0.05},
            {'name': 'Lateral Runout (LR)', 'value': lr_val, 'unit': 'mm', 'tolerance': '±0.003',
             'passed': float(lr_val) <= 0.15 and float(lr_val) >= 0.05},
            {'name': 'Conicity', 'value': conicity_val, 'unit': 'mm', 'tolerance': '±0.001',
             'passed': float(conicity_val) <= 0.1},
            {'name': 'Eccentricity', 'value': f"{0.01 + i * 0.0001:.4f}", 'unit': 'mm', 'tolerance': '±0.01',
             'passed': float(f"{0.01 + i * 0.0001:.4f}") <= 0.02},
            {'name': 'Static Imbalance', 'value': f"{10.5 + i * 0.05:.2f}", 'unit': 'g', 'tolerance': '≤ 20',
             'passed': float(f"{10.5 + i * 0.05:.2f}") <= 20},
        ]
        
        # 根据 detailed_measurements 重新判断总状态
        final_status = 'OK'
        for m in detailed_measurements:
            # 模拟第 5, 7, 10, 15, ... 条数据失败
            if not m['passed'] or i % 5 == 0 or i % 7 == 0: 
                final_status = 'NOK'
                break
        
        measurement_summary = (
            f"RR: {rr_val} mm | LR: {lr_val} mm | Conicity: {conicity_val} mm"
        )
        
        data.append({
            'id': i,
            'wheel_id': wheel_id,
            'date': date_str,
            'status': final_status,
            'measurement_data': measurement_summary,
            'measurements': detailed_measurements # <--- 详细测量数据
        })
    # 按照时间倒叙排列，最新数据在前 (Latest data at index 0)
    data.reverse() 
    return data

def init_test_data():
    """
    初始化测试数据：模拟生成wheel记录并批量保存到数据库
    参考 get_simulated_data 的实现方式
    """
    wheels_data = []
    measurement_data = []
    # 生成45条测试数据，与 get_simulated_data 保持一致
    base_timestamp = int(time.time()) - 86400 * 45
    
    for i in range(1, 46):
        timestamp = base_timestamp + i * 1800  # 30分钟间隔
        # 保证 ID 的日期部分是 YYYYMMDD 格式
        wheel_id = f"{time.strftime('%Y%m%d', time.localtime(timestamp))}-{i:03d}"
        
        # 生成开始和结束时间
        # start_time = datetime.datetime.fromtimestamp(timestamp)
        # 结束时间在开始时间后约30分钟
        # end_time = datetime.datetime.fromtimestamp(timestamp + 1800)

        date = '2026/01/04';
        first_name = 'John';
        surname = 'Doe';
    
        # 模拟实际测量数据 (RR, LR, Conicity)
        rr_val = f"{0.12 + i * 0.002:.3f}"
        lr_val = f"{0.08 + i * 0.001:.3f}"
        conicity_val = f"{0.05 + i * i * 0.000005:.3f}"
        
        # 详细测量数据结构
        detailed_measurements = [
            {'name': 'g2-1', 'value': rr_val, 'unit': 'mm', 'lower_limit': '-0.241', 
             'upper_limit': '-0.246'},
            {'name': 'g2-2', 'value': rr_val, 'unit': 'mm', 'lower_limit': '-0.242', 
             'upper_limit': '-0.247'},
             {'name': 'g2-3', 'value': rr_val, 'unit': 'mm', 'lower_limit': '-0.243', 
             'upper_limit': '-0.248'},
             {'name': 'g1-1', 'value': rr_val, 'unit': 'mm', 'lower_limit': '-0.241', 
             'upper_limit': '-0.246'},
             {'name': 'g1-2', 'value': rr_val, 'unit': 'mm', 'lower_limit': '-0.241', 
             'upper_limit': '-0.246'},
             {'name': 'g1-3', 'value': rr_val, 'unit': 'mm', 'lower_limit': '-0.241', 
             'upper_limit': '-0.246'},
             {'name': 'cylindricity x1', 'value': rr_val, 'unit': 'mm', 'lower_limit': '', 
             'upper_limit': ''},
        ]
        
        # 根据测量数据判断总状态
        final_status = 'OK'
        for m in detailed_measurements:
            m['wheel_id'] = wheel_id
            measurement_data.append({
                'wheel_id': m['wheel_id'],
                'name': m['name'],
                'value': m['value'],
                'unit': m['unit'],
                'lower_limit': m['lower_limit'],
                'upper_limit': m['upper_limit']
            })
        
        # 构建原始数据字典（raw_data）
        raw_data = {
            'wheel_id': wheel_id,
            'measurements': detailed_measurements,
            'status': final_status,
            'rr': rr_val,
            'lr': lr_val,
            'conicity': conicity_val,
            'timestamp': timestamp,
        }
        
        # 添加到wheels_data列表
        wheels_data.append({
            'wheel_id': wheel_id,
            'date': date,
            'first_name': first_name,
            'surname': surname,
        })
    
    # 调用批量保存函数
    try:
        saved_count = batch_save_wheels(wheels_data)
        print(f"--- 测试数据初始化完成，已保存 {saved_count} 条wheel记录 ---")
        saved_measurement_count = batch_save_measurements(measurement_data)
        print(f"--- 测试数据初始化完成，已保存 {saved_measurement_count} 条measurement记录 ---")
        return saved_count
    except Exception as e:
        print(f"--- 测试数据初始化失败: {e} ---")
        raise

def filter_and_paginate_data(all_data, search_query, start_date, end_date, page):
    """根据查询和日期过滤并分页数据"""
    filtered_data = all_data

    if search_query:
        search_query = search_query.lower()
        # 允许搜索 Wheel ID 或 Status
        filtered_data = [
            d for d in filtered_data 
            if search_query in d['wheel_id'].lower() or search_query in d['status'].lower()
        ]

    if start_date:
        # 简化日期过滤，仅比较日期部分
        try:
            start_ts = datetime.datetime.strptime(start_date, '%Y-%m-%d')
            filtered_data = [
                d for d in filtered_data 
                if datetime.datetime.strptime(d['date'].split()[0], '%Y-%m-%d') >= start_ts
            ]
        except ValueError:
            pass # 忽略无效日期
            
    if end_date:
        # 确保包含结束日期的整天
        try:
            end_ts = datetime.datetime.strptime(end_date, '%Y-%m-%d') + datetime.timedelta(days=1)
            filtered_data = [
                d for d in filtered_data 
                if datetime.datetime.strptime(d['date'].split()[0], '%Y-%m-%d') < end_ts
            ]
        except ValueError:
            pass # 忽略无效日期
    
    total_items = len(filtered_data)
    total_pages = ceil(total_items / PER_PAGE)
    
    # 分页
    start_index = (page - 1) * PER_PAGE
    end_index = start_index + PER_PAGE
    paginated_data = filtered_data[start_index:end_index]
    
    return paginated_data, total_items, total_pages

def get_db():
    """获取数据库连接"""
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row  # 返回字典格式的行
    return conn

def update_wheel_file_path(wheel_id, file_path):
    """
    更新wheel表的file_path字段
    
    Args:
        wheel_id: 车轮ID (字符串)
        file_path: 文件路径 (字符串)
    
    Returns:
        bool: 更新成功返回True，失败返回False
    
    Raises:
        ValueError: 如果wheel_id为空
    """
    if not wheel_id:
        raise ValueError("wheel_id不能为空")
    
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        # 检查wheel_id是否存在
        cursor.execute('SELECT id FROM wheel WHERE wheel_id = ?', (wheel_id,))
        if not cursor.fetchone():
            conn.close()
            return False
        
        # 更新file_path字段
        cursor.execute(
            'UPDATE wheel SET file_path = ? WHERE wheel_id = ?',
            (file_path, wheel_id)
        )
        
        conn.commit()
        updated_rows = cursor.rowcount
        conn.close()
        
        return updated_rows > 0
        
    except Exception as e:
        conn.rollback()
        conn.close()
        print(f"更新file_path失败: {e}")
        raise

def get_wheel_info(wheel_id):
    """
    根据wheel_id查询wheel表和measurements表，返回完整的wheel数据
    
    Args:
        wheel_id: 车轮ID (字符串)
    
    Returns:
        dict: wheel_data字典，包含以下字段：
            - id: wheel表的id
            - wheel_id: 车轮ID
            - start: 开始时间
            - end: 结束时间
            - raw_data: 原始数据（字典格式）
            - checksum: 校验和
            - created_at: 创建时间
            - date: 日期字符串（格式: 'YYYY-MM-DD HH:MM:SS'）
            - status: 状态（从raw_data中获取，如果没有则默认为'OK'）
            - measurement_details: 测量详情列表（从measurements表查询）
    
    Raises:
        ValueError: 如果wheel_id不存在
    """
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        # 查询wheel表
        cursor.execute('''
            SELECT id, wheel_id, date, first_name, surname, raw_data, created_at, file_path
            FROM wheel
            WHERE wheel_id = ?
        ''', (wheel_id,))
        wheel = cursor.fetchone()
        
        if not wheel:
            raise ValueError(f"Wheel with wheel_id '{wheel_id}' not found")
        
        # 查询该wheel的所有measurements
        cursor.execute('''
            SELECT name, value, unit, lower_limit, upper_limit, nominal_value
            FROM measurements
            WHERE wheel_id = ?
            ORDER BY id
        ''', (wheel_id,))
        measurements_rows = cursor.fetchall()
        
        # 构建measurement_details列表
        measurement_details = []
        for m in measurements_rows:
            measurement_detail = {
                'name': m['name'] or '',
                'value': m['value'] or '',
                'unit': m['unit'] or '',
                'lower_limit': m['lower_limit'] or '',
                'upper_limit': m['upper_limit'] or '',
                'nominal_value': m['nominal_value'] or ''
            }
            measurement_details.append(measurement_detail)
        
        # 获取日期（优先使用date，否则使用created_at）
        date_field = wheel['date'] if wheel['date'] else wheel['created_at']
        if isinstance(date_field, str):
            date_str = date_field
        elif date_field:
            # 如果是datetime对象，直接格式化；如果是字符串，直接使用
            date_str = date_field.strftime('%Y-%m-%d %H:%M:%S') if hasattr(date_field, 'strftime') else str(date_field)
        else:
            date_str = ''
        
        # 解析raw_data（如果是JSON字符串则解析为字典）
        raw_data_dict = None
        if wheel['raw_data']:
            try:
                raw_data_dict = json.loads(wheel['raw_data']) if isinstance(wheel['raw_data'], str) else wheel['raw_data']
            except (json.JSONDecodeError, TypeError):
                raw_data_dict = None
        
        # 尝试从raw_data中获取status，如果没有则默认为'OK'
        status = 'OK'
        if raw_data_dict and isinstance(raw_data_dict, dict) and 'status' in raw_data_dict:
            status = raw_data_dict['status']
        
        # 构建返回的wheel_data字典
        wheel_data = {
            'id': wheel['id'],
            'wheel_id': wheel['wheel_id'],
            'first_name': wheel['first_name'],
            'surname': wheel['surname'],
            'raw_data': raw_data_dict if raw_data_dict else wheel['raw_data'],
            'created_at': wheel['created_at'],
            'date': date_str,
            'status': status,
            'file_path': wheel['file_path'] if 'file_path' in wheel else None,
            'measurement_details': measurement_details
        }
        
        return wheel_data
        
    except sqlite3.Error as e:
        print(f"查询wheel信息时出错: {e}")
        raise
    finally:
        conn.close()

def getLastData():
    """
    查询wheels表最近一条创建时间的数据，返回完整的wheel数据
    
    Returns:
        dict: wheel_data字典，包含以下字段：
            - id: wheel表的id
            - wheel_id: 车轮ID
            - start: 开始时间
            - end: 结束时间
            - raw_data: 原始数据（字典格式）
            - checksum: 校验和
            - created_at: 创建时间
            - date: 日期字符串（格式: 'YYYY-MM-DD HH:MM:SS'）
            - status: 状态（从raw_data中获取，如果没有则默认为'OK'）
            - measurement_details: 测量详情列表（从measurements表查询）
        
        None: 如果表中没有数据
    """
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        # 查询wheel表最近一条记录（按created_at降序排列）
        cursor.execute('''
            SELECT id, wheel_id, date, first_name, surname, raw_data, created_at, file_path
            FROM wheel
            ORDER BY created_at DESC
            LIMIT 1
        ''')
        wheel = cursor.fetchone()
        
        if not wheel:
            return None
        
        wheel_id = wheel['wheel_id']
        
        # 查询该wheel的所有measurements
        cursor.execute('''
            SELECT name, value, unit, lower_limit, upper_limit, nominal_value
            FROM measurements
            WHERE wheel_id = ?
            ORDER BY id
        ''', (wheel_id,))
        measurements_rows = cursor.fetchall()
        
        # 构建measurement_details列表
        measurement_details = []
        for m in measurements_rows:
            measurement_detail = {
                'name': m['name'] or '',
                'value': m['value'] or '',
                'unit': m['unit'] or '',
                'lower_limit': m['lower_limit'] or '',
                'upper_limit': m['upper_limit'] or '',
                'nominal_value': m['nominal_value'] or ''
            }
            measurement_details.append(measurement_detail)
        
        # 获取日期（优先使用start，否则使用created_at）
        date_field = wheel['date'] if wheel['date'] else wheel['created_at']
        if isinstance(date_field, str):
            date_str = date_field
        elif date_field:
            # 如果是datetime对象，直接格式化；如果是字符串，直接使用
            date_str = date_field.strftime('%Y-%m-%d %H:%M:%S') if hasattr(date_field, 'strftime') else str(date_field)
        else:
            date_str = ''
        
        # 解析raw_data（如果是JSON字符串则解析为字典）
        raw_data_dict = None
        if wheel['raw_data']:
            try:
                raw_data_dict = json.loads(wheel['raw_data']) if isinstance(wheel['raw_data'], str) else wheel['raw_data']
            except (json.JSONDecodeError, TypeError):
                raw_data_dict = None
        
        # 尝试从raw_data中获取status，如果没有则默认为'OK'
        status = 'OK'
        if raw_data_dict and isinstance(raw_data_dict, dict) and 'status' in raw_data_dict:
            status = raw_data_dict['status']
        
        # 构建返回的wheel_data字典
        wheel_data = {
            'id': wheel['id'],
            'wheel_id': wheel['wheel_id'],
            'first_name': wheel['first_name'],
            'surname': wheel['surname'],
            'raw_data': raw_data_dict if raw_data_dict else wheel['raw_data'],
            'created_at': wheel['created_at'],
            'date': date_str,
            'status': status,
            'file_path': wheel['file_path'] if 'file_path' in wheel else None,
            'measurement_details': measurement_details
        }
        
        return wheel_data
        
    except sqlite3.Error as e:
        print(f"查询最近wheel数据时出错: {e}")
        raise
    finally:
        conn.close()

def page_query_report(search_query='', start_date=None, end_date=None, page=1, per_page=PER_PAGE):
    """
    从数据库查询wheel和measurements数据，支持分页和筛选
    
    Args:
        search_query: 搜索关键词（搜索wheel_id）
        start_date: 开始日期 (格式: 'YYYY-MM-DD')
        end_date: 结束日期 (格式: 'YYYY-MM-DD')
        page: 页码（从1开始）
        per_page: 每页记录数
    
    Returns:
        tuple: (paginated_data, total_items, total_pages)
            - paginated_data: 当前页的数据列表
            - total_items: 总记录数
            - total_pages: 总页数
    """
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        # 构建基础查询和WHERE条件
        where_conditions = []
        params = []
        
        # 搜索条件：按wheel_id搜索
        if search_query:
            where_conditions.append("w.wheel_id LIKE ?")
            params.append(f"%{search_query}%")
        
        # 日期筛选条件：使用start字段或created_at字段
        if start_date:
            try:
                # 确保日期格式正确
                start_datetime = datetime.datetime.strptime(start_date, '%Y-%m-%d')
                start_str = start_datetime.strftime('%Y-%m-%d')
                # 使用SUBSTR提取日期部分进行比较，支持start字段或created_at字段
                where_conditions.append("(SUBSTR(w.date, 1, 10) >= ? OR (w.date IS NULL AND SUBSTR(w.created_at, 1, 10) >= ?))")
                params.append(start_str)
                params.append(start_str)
            except ValueError:
                pass  # 忽略无效日期
        
        if end_date:
            try:
                # 结束日期需要包含整天，所以加1天
                end_datetime = datetime.datetime.strptime(end_date, '%Y-%m-%d') + datetime.timedelta(days=1)
                end_str = end_datetime.strftime('%Y-%m-%d')
                where_conditions.append("(SUBSTR(w.date, 1, 10) < ? OR (w.date IS NULL AND SUBSTR(w.created_at, 1, 10) < ?))")
                params.append(end_str)
                params.append(end_str)
            except ValueError:
                pass  # 忽略无效日期
        
        # 构建WHERE子句
        where_clause = "WHERE " + " AND ".join(where_conditions) if where_conditions else ""
        
        # 查询总记录数
        count_query = f"SELECT COUNT(*) as total FROM wheel w {where_clause}"
        cursor.execute(count_query, params)
        total_items = cursor.fetchone()['total']
        total_pages = ceil(total_items / per_page) if total_items > 0 else 0
        
        # 计算分页偏移量
        offset = (page - 1) * per_page
        
        # 查询分页数据（按时间倒序，最新数据在前）
        query = f"""
            SELECT w.id, w.wheel_id, w.date, w.first_name, w.surname, w.raw_data, w.created_at
            FROM wheel w
            {where_clause}
            ORDER BY COALESCE(w.created_at,w.date) DESC
            LIMIT ? OFFSET ?
        """
        query_params = params + [per_page, offset]
        cursor.execute(query, query_params)
        wheels = cursor.fetchall()
        
        # 构建返回数据
        paginated_data = []
        for wheel in wheels:
            wheel_id = wheel['wheel_id']
            
            # 获取日期（优先使用start，否则使用created_at）
            date_field = wheel['date'] if wheel['date'] else wheel['created_at']
            if isinstance(date_field, str):
                date_str = date_field
            elif date_field:
                # 如果是datetime对象，直接格式化；如果是字符串，直接使用
                date_str = date_field.strftime('%Y-%m-%d %H:%M:%S') if hasattr(date_field, 'strftime') else str(date_field)
            else:
                date_str = ''
            
            # 查询该wheel的所有measurements
            cursor.execute('''
                SELECT name, value, unit, lower_limit, upper_limit
                FROM measurements
                WHERE wheel_id = ?
                ORDER BY id
            ''', (wheel_id,))
            measurements_rows = cursor.fetchall()
            
            # 构建measurements列表
            detailed_measurements = []
            measurement_summary_parts = []
            for m in measurements_rows:
                measurement = {
                    'name': m['name'],
                    'value': m['value'],
                    'unit': m['unit'],
                    'lower_limit': m['lower_limit'] or '',
                    'upper_limit': m['upper_limit'] or ''
                }
                detailed_measurements.append(measurement)
                
                # 构建测量摘要（取前3个主要测量项）
                if len(measurement_summary_parts) < 3 and m['name'] and m['value']:
                    measurement_summary_parts.append(f"{m['name']}: {m['value']} {m['unit'] or ''}")
            
            measurement_summary = " | ".join(measurement_summary_parts) if measurement_summary_parts else ""
            
            # 尝试从raw_data中获取status，如果没有则默认为'OK'
            status = 'OK'
            if wheel['raw_data']:
                try:
                    raw_data_dict = json.loads(wheel['raw_data']) if isinstance(wheel['raw_data'], str) else wheel['raw_data']
                    if isinstance(raw_data_dict, dict) and 'status' in raw_data_dict:
                        status = raw_data_dict['status']
                except (json.JSONDecodeError, TypeError):
                    pass
            
            paginated_data.append({
                'id': wheel['id'],
                'wheel_id': wheel_id,
                'date': date_str,
                'status': status,
                'measurement_data': measurement_summary,
                'measurements': detailed_measurements
            })
        
        return paginated_data, total_items, total_pages
        
    except sqlite3.Error as e:
        print(f"查询数据库时出错: {e}")
        raise
    finally:
        conn.close()

def batch_save_wheels(wheels_data):
    """
    批量保存wheel记录到数据库
    
    Args:
        wheels_data: wheel记录列表，每个记录是一个字典，包含以下字段：
            - wheel_id: 车轮ID (必需)
            - first_name: 名字 (可选，字符串)
            - surname: 姓氏 (可选，字符串)
            - date: 日期 (可选，字符串)
            - raw_data: 原始数据 (可选，字典或JSON字符串)
            - status: 状态 (可选，字符串，如：OK/NOK)
    
    Returns:
        int: 成功保存的记录数
    """
    if not wheels_data:
        return 0
    
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    
    try:
        # 准备批量插入的数据
        insert_data = []
        for wheel in wheels_data:
            wheel_id = wheel.get('wheel_id')
            if not wheel_id:
                continue  # 跳过没有wheel_id的记录
            
            # 处理名字
            first_name = wheel.get('first_name')
            first_name = str(first_name).strip() if first_name else None
            
            # 处理姓氏
            surname = wheel.get('surname')
            surname = str(surname).strip() if surname else None
            
            # 处理日期
            date = wheel.get('date')
            if date:
                if isinstance(date, datetime.datetime):
                    date = date.strftime('%Y-%m-%d')
                elif isinstance(date, str):
                    date = date.strip() if date.strip() else None
                else:
                    date = None
            else:
                date = None
            
            # 处理原始数据（转换为JSON字符串）
            raw_data = wheel.get('raw_data')
            if raw_data:
                if isinstance(raw_data, dict):
                    raw_data_str = json.dumps(raw_data, ensure_ascii=False)
                elif isinstance(raw_data, str):
                    raw_data_str = raw_data
                else:
                    raw_data_str = json.dumps(raw_data, ensure_ascii=False)
            else:
                raw_data_str = None
            
            # 处理状态
            status = wheel.get('status')
            status = str(status).strip() if status else None
            
            insert_data.append((wheel_id, first_name, surname, date, raw_data_str, status))
        
        if not insert_data:
            return 0
        
        # 使用executemany进行批量插入
        # 注意：显式设置created_at为本地时间，而不是使用数据库默认的CURRENT_TIMESTAMP（UTC时间）
        local_time_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        cursor.executemany('''
            INSERT INTO wheel (wheel_id, first_name, surname, date, raw_data, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', [(row[0], row[1], row[2], row[3], row[4], row[5], local_time_str) for row in insert_data])
        
        conn.commit()
        saved_count = len(insert_data)
        print(f"成功批量保存 {saved_count} 条wheel记录到数据库")
        return saved_count
        
    except sqlite3.Error as e:
        conn.rollback()
        print(f"批量保存wheel记录时出错: {e}")
        raise
    finally:
        conn.close()

def batch_save_measurements(measurements_data):
    """
    批量保存measurement记录到数据库
    
    Args:
        measurements_data: measurement测量记录列表，每个记录是一个字典，包含以下字段：
            - wheel_id: 车轮ID (必需)
            - name: 测量项目 (字符串)
            - value: 测量值 (字符串)
            - unit: 单位 (字符串)
            - lower_limit: 低误差区间值 (字符串，可选)
            - upper_limit: 高误差区间值 (字符串，可选)
            - nominal_value: 名义值 (字符串，可选)
    
    Returns:
        int: 成功保存的记录数
    """
    if not measurements_data:
        return 0
    
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    
    try:
        # 检查并添加缺失的字段（用于已存在的数据库）
        try:
            cursor.execute("ALTER TABLE measurements ADD COLUMN lower_limit TEXT")
            conn.commit()
        except sqlite3.OperationalError:
            pass  # 字段已存在
        
        try:
            cursor.execute("ALTER TABLE measurements ADD COLUMN upper_limit TEXT")
            conn.commit()
        except sqlite3.OperationalError:
            pass  # 字段已存在
        
        # 准备批量插入的数据（将字典列表转换为元组列表）
        insert_data = []
        for measurement in measurements_data:
            wheel_id = measurement.get('wheel_id')
            if not wheel_id:
                continue  # 跳过没有wheel_id的记录
            
            name = measurement.get('name', '')
            value = measurement.get('value', '')
            unit = measurement.get('unit', '')
            lower_limit = measurement.get('lower_limit', '')
            upper_limit = measurement.get('upper_limit', '')
            nominal_value = measurement.get('nominal_value', '')
            insert_data.append((wheel_id, name, value, unit, lower_limit, upper_limit, nominal_value))
        
        if not insert_data:
            return 0
        
        # 使用executemany进行批量插入
        # 注意：显式设置created_at为本地时间，而不是使用数据库默认的CURRENT_TIMESTAMP（UTC时间）
        local_time_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        cursor.executemany('''
            INSERT INTO measurements (wheel_id, name, value, unit, lower_limit, upper_limit, nominal_value, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', [(row[0], row[1], row[2], row[3], row[4], row[5], row[6], local_time_str) for row in insert_data])
        
        conn.commit()
        saved_count = len(insert_data)
        print(f"成功批量保存 {saved_count} 条measurements记录到数据库")
        return saved_count
        
    except sqlite3.Error as e:
        conn.rollback()
        print(f"批量保存measurements记录时出错: {e}")
        raise
    finally:
        conn.close()

# --- 路由定义 (Routes) ---

@app.route('/', methods=['GET'])
def dashboard():
    """主仪表盘，仅显示状态和最新生产记录"""
    
    all_data = get_simulated_data()
    
    # 获取系统状态
    system_status = get_system_status()
    latest_wheel = getLastData();

    # 不再处理搜索和分页参数，直接返回
    return render_template('index.html',
                           status=system_status,
                           latest_wheel=latest_wheel,
                           is_admin=session.get('logged_in', False),
                           current_year=CURRENT_YEAR) # 传递年份

@app.route('/report_archive', methods=['GET'])
def report_archive():
    """独立的报告归档查询页面"""
    
    # 接收所有查询和分页参数
    search_query = request.args.get('q', '')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    page = request.args.get('page', 1, type=int)
    
    # all_data = get_simulated_data()
    # paginated_data, total_items, total_pages = filter_and_paginate_data(
    #     all_data, search_query, start_date, end_date, page
    # )
    paginated_data, total_items, total_pages = page_query_report(
        search_query, start_date, end_date, page
    )
    
    return render_template('archive.html',
                           results=paginated_data,
                           total_items=total_items,
                           total_pages=total_pages,
                           page=page,
                           search_query=search_query,
                           start_date=start_date,
                           end_date=end_date,
                           is_admin=session.get('logged_in', False),
                           current_year=CURRENT_YEAR) # 传递年份


@app.route('/login', methods=['GET', 'POST'])
def login():
    """级别 2 登录页面 (用于 Admin Config 访问)"""
    next_url = request.args.get('next', url_for('dashboard'))
    error = None

    if request.method == 'POST':
        username = 'admin'
        password = request.form.get('password')
        
        conn = get_db()
        user = conn.execute(
            'SELECT * FROM users WHERE username = ?', (username,)
        ).fetchone()
        conn.close()
        
        if user and check_password_hash(user['password'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['logged_in'] = True
            return redirect(next_url)
        error = "Invalid password for Level 2 access."

        # if password == ADMIN_PASSWORD:
        #     session['logged_in'] = True
        #     return redirect(next_url) 
        # error = "Invalid password for Level 2 access."
    
    # POST 失败时，返回 dashboard 模板，依赖其 modal 显示错误
    if request.method == 'POST':
        # 重新获取 dashboard 所需的状态数据
        status = get_system_status()
        latest_wheel = get_simulated_data()[0] if get_simulated_data() else None
        
        return render_template('index.html', 
                               status=status, 
                               latest_wheel=latest_wheel, 
                               is_admin=session.get('logged_in', False),
                               error=error,
                               current_year=CURRENT_YEAR)
    
    # GET 请求或非POST错误，重定向到 Dashboard
    return redirect(url_for('dashboard'))


@app.route('/logout')
def logout():
    """注销管理员会话"""
    session.pop('logged_in', None)
    return redirect(url_for('dashboard'))

@app.route('/admin_config', methods=['GET', 'POST'])
@admin_auth_required
def admin_config():
    """级别 2：系统配置页面"""
    current_time_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today_date_str = datetime.datetime.now().strftime("%Y-%m-%d")
    message = "Welcome to Admin Configuration."

    if request.method == 'POST':
        # 模拟处理配置保存
        new_printer_ip = request.form.get('printer_ip')
        new_time = request.form.get('system_time')
        
        # 实际项目中，这里会执行 NTP/RTC 同步和配置写入
        print(f"--- Action: System Config Updated ---")
        print(f"Printer IP set to: {new_printer_ip}")
        print(f"System Time set to: {new_time}")
        
        message = f"Configuration Saved! Printer IP updated to {new_printer_ip}. System Time Calibrated to {new_time}."
    
    return render_template('admin.html', 
                           message=message, 
                           admin_password=ADMIN_PASSWORD,
                           current_time=current_time_str, # 实时时间
                           today_date=today_date_str,
                           current_year=CURRENT_YEAR) # 传递年份

@app.route('/preview_report/<string:wheel_id>')
def preview_report(wheel_id):
    """报告预览页面"""
    # all_data = get_simulated_data()
    # # 查找匹配的 wheel
    # wheel = next((d for d in all_data if d['id'] == wheel_id), None)
    wheel = get_wheel_info(wheel_id)

    if not wheel:
        return "Report not found", 404
    
    # 渲染模板，传递详细测量数据
    rendered_html = render_template('datareport.html', 
                           wheel=wheel, 
                           time=datetime.datetime.now(),
                           is_pdf_export=False,
                           is_admin=session.get('logged_in', False),
                           current_year=CURRENT_YEAR) # 传递年份
    
    # 转换图片路径为浏览器可访问的路径（将 static/ 转换为 /static/）
    rendered_html = convert_image_paths_for_browser(rendered_html)
    
    # 创建响应对象
    response = make_response(rendered_html)
    response.headers['Content-Type'] = 'text/html; charset=utf-8'
    return response

@app.route('/download_pdf/<string:wheel_id>')
def download_pdf(wheel_id):
    """下载单个 PDF 文件"""
    # all_data = get_simulated_data()
    # wheel = next((d for d in all_data if d['id'] == wheel_id), None)
    wheel = get_wheel_info(wheel_id)

    if not wheel:
        return "Report not found", 404

    # 检查是否有已存储的 PDF 文件路径
    file_path = wheel.get('file_path')
    if file_path and file_path.strip():
        # 如果 file_path 有值，检查文件是否存在
        if os.path.exists(file_path) and os.path.isfile(file_path):
            try:
                # 直接读取并返回已存在的 PDF 文件
                return send_file(
                    file_path,
                    mimetype='application/pdf',
                    as_attachment=True,
                    download_name=f"Report_{wheel['wheel_id']}.pdf"
                )
            except Exception as e:
                print(f"读取已存储的PDF文件失败: {e}")
                # 如果读取失败，继续走生成流程
                pass
        else:
            print(f"file_path 指定的文件不存在: {file_path}，将重新生成PDF")

    if not PDF_ENABLED:
        return "PDF generation is disabled. Please configure 'path_wkhtmltopdf' in app.py.", 500

    # 1. 渲染 HTML 内容（PDF 专用模式）
    rendered_html = render_template('datareport.html', 
                                    wheel=wheel, 
                                    time=datetime.datetime.now(),
                                    is_pdf_export=True,
                                    is_admin=session.get('logged_in', False),
                                    current_year=CURRENT_YEAR) # 传递年份
    
    # 1.5. 转换图片路径为绝对路径（以便 wkhtmltopdf 能够访问）
    rendered_html = convert_image_paths_for_pdf(rendered_html)
    
    # 2. 生成 PDF
    try:
        # 使用配置，如果配置为 None (即假定在 PATH 中)，则只传递 None
        # 添加更多选项以帮助调试图片加载问题
        pdf_options = {
            'quiet': '',
            'enable-local-file-access': None,  # 允许访问本地文件
            'no-stop-slow-scripts': None,  # 不停止慢脚本
            'orientation': 'Landscape',  # 设置为横向
            'page-size': 'A4',  # 页面大小
            'margin-top': '3mm',  # 最小上边距
            'margin-right': '3mm',  # 最小右边距
            'margin-bottom': '3mm',  # 最小下边距
            'margin-left': '3mm',  # 最小左边距
            'disable-smart-shrinking': None,  # 禁用智能缩放
        }
        pdf_binary = pdfkit.from_string(
            rendered_html, 
            False, 
            configuration=config,
            options=pdf_options
        )
    except Exception as e:
        error_msg = str(e)
        print(f"PDF generation failed: {error_msg}")
        print(f"Error type: {type(e).__name__}")
        
        # 如果是 ProtocolUnknownError，提供更具体的帮助信息
        if 'ProtocolUnknownError' in error_msg or 'ProtocolUnknown' in error_msg:
            return f"PDF生成错误：图片路径格式问题。请检查图片文件是否存在，路径是否正确。错误详情: {error_msg}", 500
        
        # 返回更详细的错误信息，提醒用户检查路径
        return f"Error generating PDF. Check wkhtmltopdf configuration: {error_msg}. Please ensure wkhtmltopdf is installed and its path is correctly set in app.py.", 500
        
    # 3. 存储并发送
    save_pdf_to_disk(wheel['wheel_id'], pdf_binary) # 模拟保存
    
    return send_file(
        io.BytesIO(pdf_binary),
        mimetype='application/pdf',
        as_attachment=True,
        download_name=f"Report_{wheel['wheel_id']}.pdf"
    )

@app.route('/reprint/<string:wheel_id>')
def reprint(wheel_id):
    """模拟重打报告"""
    # 实际项目中，这里会调用 download_pdf() 逻辑，然后将 PDF 发送到配置的打印机 IP
    # 这里我们只模拟动作
    print(f"--- Action: Re-printing Report for Wheel ID {wheel_id} to 192.168.1.100 ---")
    
    # 模拟重定向回预览页或 Archive 页
    return redirect(url_for('report_archive')) # 重定向回归档页

@app.route('/download_zip')
@admin_auth_required
def download_zip():
    """级别 2：批量 ZIP 归档下载，从数据库查询并根据 file_path 压缩"""
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    
    if not start_date_str or not end_date_str:
        return "Error: Start date and end date are required for ZIP download.", 400

    print(f"--- Action: Generating ZIP archive from {start_date_str} to {end_date_str} ---")
    
    # 从数据库查询指定日期范围内的wheel数据
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        # 构建WHERE条件
        where_conditions = []
        params = []
        
        # 日期筛选条件：筛选wheel表的date字段
        if start_date_str:
            try:
                start_datetime = datetime.datetime.strptime(start_date_str, '%Y/%m/%d')
                start_str = start_datetime.strftime('%Y/%m/%d')
                # 使用SUBSTR提取日期部分进行比较
                where_conditions.append("SUBSTR(w.date, 1, 10) >= ?")
                params.append(start_str)
            except ValueError:
                pass  # 忽略无效日期
        
        if end_date_str:
            try:
                # 结束日期需要包含整天，所以加1天
                end_datetime = datetime.datetime.strptime(end_date_str, '%Y/%m/%d') + datetime.timedelta(days=1)
                end_str = end_datetime.strftime('%Y/%m/%d')
                where_conditions.append("SUBSTR(w.date, 1, 10) < ?")
                params.append(end_str)
            except ValueError:
                pass  # 忽略无效日期
        
        # 构建WHERE子句
        where_clause = "WHERE " + " AND ".join(where_conditions) if where_conditions else ""
        
        # 查询所有符合条件的数据（按时间倒序）
        query = f"""
            SELECT w.id, w.wheel_id, w.date, w.file_path
            FROM wheel w
            {where_clause}
            ORDER BY COALESCE(w.created_at, w.date) DESC
        """
        cursor.execute(query, params)
        wheels = cursor.fetchall()
        
        if not wheels:
            conn.close()
            return f"No reports found between {start_date_str} and {end_date_str}.", 404

        zip_buffer = io.BytesIO()
        files_added = 0
        
        try:
            with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for wheel_row in wheels:
                    wheel_id = wheel_row['wheel_id']
                    file_path = wheel_row['file_path']
                    date_field = wheel_row['date']
                    
                    # 如果 file_path 有值且文件存在，读取本地文件
                    if file_path and file_path.strip() and os.path.exists(file_path) and os.path.isfile(file_path):
                        try:
                            # 读取本地PDF文件
                            with open(file_path, 'rb') as f:
                                pdf_binary = f.read()
                            
                            # 定义归档路径：data/YYYY/MM/DD/wheelID.pdf
                            if date_field:
                                date_part = date_field.split()[0].replace('-', '/')
                            else:
                                # 如果没有日期，使用当前日期
                                date_part = datetime.datetime.now().strftime('%Y/%m/%d')
                            
                            archive_filename = f"data/{date_part}/{wheel_id}.pdf"
                            
                            # 写入 ZIP 文件
                            zip_file.writestr(archive_filename, pdf_binary)
                            files_added += 1
                            print(f"已添加文件到ZIP: {file_path} -> {archive_filename}")
                            
                        except Exception as e:
                            print(f"读取文件失败 {file_path}: {e}")
                            continue
                    else:
                        # file_path 没有值或文件不存在，跳过
                        if file_path:
                            print(f"文件不存在或无效: {file_path}，跳过 wheel_id: {wheel_id}")
                        else:
                            print(f"wheel_id: {wheel_id} 没有 file_path，跳过")
                
        except Exception as e:
            conn.close()
            print(f"ZIP generation error: {e}")
            return f"Error: Could not create ZIP archive. {str(e)}", 500
        
        finally:
            conn.close()
        
        if files_added == 0:
            return "No valid PDF files found with file_path in the specified date range.", 404
            
    except sqlite3.Error as e:
        conn.close()
        print(f"数据库查询错误: {e}")
        return f"Error: Database query failed. {str(e)}", 500
            
    # 发送 ZIP 文件
    zip_buffer.seek(0)
    zip_filename = f"DataBox_Archive_{start_date_str}_to_{end_date_str}.zip"

    return send_file(
        zip_buffer,
        mimetype='application/zip',
        as_attachment=True,
        download_name=zip_filename
    )

if __name__ == '__main__':
    # 启动应用时打印管理员密码提示
    print(f"\n--- DataBox Pro LIGHT Started ---")
    print(f"Admin Password Hint: {ADMIN_PASSWORD}")
    print(f"Access Dashboard at: http://127.0.0.1:5000/")
    print(f"Access Archive at: http://127.0.0.1:5000/report_archive")
    print(f"---------------------------------\n")
    
    # 初始化测试数据（可选，根据需要取消注释）
    # init_test_data()
    # threading.Thread(target=plc_polling_loop, daemon=True).start()
    app.run(debug=True)