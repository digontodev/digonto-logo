import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from synckit import core

SID = "5LEET75-Y6CFYWT-65PXDD6-XZVRIIG-EGMGOU5-LOHWEIM-OIAM5FJ-CIEAWQJ"
SCRIPT = f'''#!/bin/bash
set -euo pipefail
SERVER_ID="{SID}"
SERVER_ADDRS="tcp://192.168.2.100:22000 tcp://10.8.0.10:22000"
SERVER_LAN="192.168.2.100"     # home address of digonto-home
SERVER_VPN="10.8.0.10"     # VPN address of digonto-home
'''


class T(unittest.TestCase):
    def test_parse_join(self):
        j = core.parse_join(SCRIPT)
        self.assertEqual(j["id"], SID)
        self.assertEqual(j["lan"], "192.168.2.100")
        self.assertEqual(j["vpn"], "10.8.0.10")
        self.assertEqual(len(j["addrs"]), 2)

    def test_template_refused(self):
        with self.assertRaises(core.SyncError):
            core.parse_join(SCRIPT.replace(SID, "__SERVER_ID__"))


if __name__ == "__main__":
    unittest.main()
