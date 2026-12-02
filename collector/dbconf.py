"""阿里云MySQL连接配置。密码加密存在服务器mysql.enc，和飞书地址同一把密钥，不进代码、命令行参数和日志。

保存密码：在自己电脑上运行 ssh root@<服务器> /opt/tmall-promo-monitor/feasibility/collector/set-db.sh，
粘贴密码后按Ctrl+D。脚本先试连，连得上才保存。
"""
import json
import sys
from pathlib import Path

import pymysql

from collector.notify import fernet

CONF = Path('/root/.config/tmall-feasibility/mysql.enc')
HOST = 'rm-uf63mqckq16f10hjvgo.mysql.rds.aliyuncs.com'
USER = 'Yuxian'
DATABASE = 'tmall_promo_monitor'


def connect(database=DATABASE):
    conf = json.loads(fernet().decrypt(CONF.read_bytes()))
    return pymysql.connect(host=conf['host'], port=3306, user=conf['user'], password=conf['password'],
                           database=database, charset='utf8mb4', connect_timeout=10, read_timeout=120,
                           autocommit=False)


def set_password():
    password = sys.stdin.read().strip()
    if not password:
        raise SystemExit('没有读到密码')
    try:
        pymysql.connect(host=HOST, port=3306, user=USER, password=password, connect_timeout=10).close()
    except pymysql.err.OperationalError as e:
        raise SystemExit(f'连不上数据库，没有保存：{e.args[0]}')
    CONF.write_bytes(fernet().encrypt(json.dumps({'host': HOST, 'user': USER, 'password': password}).encode()))
    CONF.chmod(0o600)
    print('已保存，连接测试通过')


if __name__ == '__main__':
    set_password()
