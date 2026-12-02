# -*- coding: utf-8 -*-
"""server/tests 公共路径：确保 server/ 在 sys.path，便于 import contracts / db。"""
import os
import sys

_SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER_DIR not in sys.path:
    sys.path.insert(0, _SERVER_DIR)
