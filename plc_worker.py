try:
    import snap7
    from snap7.util import get_bool, set_bool
    SNAP7_AVAILABLE = True
except ImportError:
    SNAP7_AVAILABLE = False
    # 如果 snap7 未安装，提供占位函数
    def get_bool(*args, **kwargs):
        raise ImportError("snap7 library is not installed. Please install it with: pip install python-snap7")
    
    def set_bool(*args, **kwargs):
        raise ImportError("snap7 library is not installed. Please install it with: pip install python-snap7")

class PLCManager:
    def __init__(self, ip='192.168.0.1', db_num=100):
        if not SNAP7_AVAILABLE:
            raise ImportError("snap7 library is not installed. Please install it with: pip install python-snap7")
        self.client = snap7.client.Client()
        self.ip = ip
        self.db_num = db_num
        self.last_ready_state = False 

    def connect(self):
        if not self.client.get_connected():
            try:
                self.client.connect(self.ip, 0, 1)
            except:
                return False
        return True

    def _read_str(self, data, offset, length):
        try:
            return data[offset:offset+length].decode('ascii').strip('\x00').strip()
        except:
            return "N/A"

    def fetch_on_rising_edge(self):
        """检测上升沿并采集数据"""
        if not self.connect(): return None
        try:
            # 读取第0字节用于判断触发位
            ctrl_byte = self.client.db_read(self.db_num, 0, 1)
            current_ready = get_bool(ctrl_byte, 0, 0) # DBX0.0
            
            triggered = False
            if current_ready and not self.last_ready_state:
                triggered = True
            
            self.last_ready_state = current_ready
            
            if triggered:
                # 读取全数据
                raw = self.client.db_read(self.db_num, 0, 334)
                payload = {
                    'wheel_id': self._read_str(raw, 50, 27),  # 车轮ID  
                    'tread_dia_nominal': self._read_str(raw, 78, 5),  # 胎面直径nominal value
                    'tread_dia_measured': self._read_str(raw, 84, 5),  # 胎面直径 measured value   
                    'rim_width_nominal': self._read_str(raw, 90, 5),  # 轮辋宽度nominal value    
                    'rim_width_measured': self._read_str(raw, 96, 5),  # 轮辋宽度measured value    
                    'ta_6_no': self._read_str(raw, 102, 6),  # T a 6_Nominal value
                    'first_name': self._read_str(raw, 108, 16),  # 操作员  first name
                    'surname': self._read_str(raw, 124, 16), 
                    'g2_1_nominal': self._read_str(raw, 140, 5),  # g2_1_Nominal value
                    'g2_1_lower': self._read_str(raw, 146, 5),  # g2_1_lower value
                    'g2_1_upper': self._read_str(raw, 152, 5),  # g2_2_upper value
                    'g2_1_measured': self._read_str(raw, 158, 5),  # g2_1_Measured value
                    'g2_2_nominal': self._read_str(raw, 164, 5),  # g2_2_Nominal value
                    'g2_2_lower': self._read_str(raw, 170, 5),  # g2_2_Measured value
                    'g2_2_upper': self._read_str(raw, 176, 5),  # g1_1_Nominal value
                    'g2_2_measured': self._read_str(raw, 182, 5),  # g1_1_Measured value
                    'g2_3_nominal': self._read_str(raw, 188, 5),  # g2_3_Nominal value
                    'g2_3_lower': self._read_str(raw, 194, 5),  # g2_3_Measured value
                    'g2_3_upper': self._read_str(raw, 200, 5),  # g2_3_upper value
                    'g2_3_measured': self._read_str(raw, 206, 5),  # g2_3_Measured value
                    'g1_1_nominal': self._read_str(raw, 212, 5),  # g1_1_Nominal value
                    'g1_1_lower': self._read_str(raw, 218, 5),  # g1_1_Measured value
                    'g1_1_upper': self._read_str(raw, 224, 5),  # g1_1_upper value
                    'g1_1_measured': self._read_str(raw, 230, 5),  # g1_1_Measured value
                    'g1_2_nominal': self._read_str(raw, 236, 5),  # g1_2_Nominal value
                    'g1_2_lower': self._read_str(raw, 242, 5),  # g1_2_Measured value
                    'g1_2_upper': self._read_str(raw, 248, 5),  # g1_2_upper value
                    'g1_2_measured': self._read_str(raw, 254, 5),  # g1_2_Measured value
                    'g1_3_nominal': self._read_str(raw, 260, 5),  # g1_3_Nominal value
                    'g1_3_lower': self._read_str(raw, 266, 5),  # g1_3_Measured value
                    'g1_3_upper': self._read_str(raw, 272, 5),  # g1_3_upper value
                    'g1_3_measured': self._read_str(raw, 278, 5),  # g1_3_Measured value
                    'cylindricity_x1_nominal': self._read_str(raw, 284, 5),  # cylindricity_x1_Nominal value
                    'cylindricity_x1_measured': self._read_str(raw, 290, 5),  # cylindricity_x1_Measured value
                    'inbalance_nominal': self._read_str(raw, 296, 16),  # cylindricity_x1_upper value
                    'inbalance_measured': self._read_str(raw, 312, 6),  # cylindricity_x1_Measured value
                    'heat': self._read_str(raw, 318, 6),  # 圆度 
                    'date': self._read_str(raw, 324, 10)  # 日期    
                }
                self.send_ack()
                return payload
        except:
            pass
        return None

    def send_ack(self):
        mbyte = self.client.db_read(self.db_num, 0, 1)
        set_bool(mbyte, 0, 1, True) # DBX0.1
        self.client.db_write(self.db_num, 0, mbyte)