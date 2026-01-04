from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

db = SQLAlchemy()

class WheelRecord(db.Model):
    __tablename__ = 'wheel_records'
    id = db.Column(db.Integer, primary_key=True)
    wheel_id = db.Column(db.String(50), unique=True, nullable=False)
    tread_dia = db.Column(db.String(20))
    rim_width = db.Column(db.String(20))
    operator = db.Column(db.String(50))
    g1_val = db.Column(db.String(20))
    g2_val = db.Column(db.String(20))
    cylindricity = db.Column(db.String(20))
    imbalance = db.Column(db.String(20))
    date_plc = db.Column(db.String(20)) 
    timestamp = db.Column(db.DateTime, default=datetime.now)

    def to_dict(self):
        """将数据库对象转换为兼容原前端模板的字典格式"""
        return {
            'id': self.id,
            'wheel_id': self.wheel_id,
            'date': self.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            'status': 'OK',
            'measurement_data': f"Dia: {self.tread_dia}mm | Rim: {self.rim_width}mm",
            'operator': self.operator,
            # 兼容 preview.html 的 measurements 循环
            'measurements': [
                {'name': 'Tread Diameter', 'value': self.tread_dia, 'unit': 'mm', 'passed': True},
                {'name': 'Rim Width', 'value': self.rim_width, 'unit': 'mm', 'passed': True},
                {'name': 'Cylindricity', 'value': self.cylindricity, 'unit': 'mm', 'passed': True},
                {'name': 'Static Imbalance', 'value': self.imbalance, 'unit': 'g', 'passed': True}
            ]
        }