"""Studio uses its journaled installer; upstream sources remain in the reference checkout."""
import sys
from ap_modding import studio_installer
sys.modules[__name__] = studio_installer
