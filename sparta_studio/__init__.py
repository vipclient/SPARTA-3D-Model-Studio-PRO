"""SPARTA 3D Model Studio PRO — Counter-Strike 1.6 / GoldSrc 3D Suite."""

__version__ = "3.9.0"
__author__ = "SPARTA"
__project__ = "CS-SPARTA.COM"

import os as _os

# OpenBLAS reserves tens of megabytes per CPU thread; the studio only multiplies small matrices.
# Two threads keep the same speed and cut the committed memory from 1.1 GB to 0.5 GB on 12 threads.
_os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
