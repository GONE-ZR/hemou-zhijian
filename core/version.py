"""版本号与数据库 schema 版本（全项目唯一来源）。"""

__version__ = '0.2.0'

# 数据库结构版本：改表结构必须 +1，并在 core/store.py 的 MIGRATIONS 里补迁移。
SCHEMA_VERSION = 1
