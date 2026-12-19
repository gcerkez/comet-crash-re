#!/bin/bash
HERE=$(dirname "$(realpath "$0")")
python3 "$HERE/../savestate/obs.py" $1 2>/dev/null | python3 -c "import json,sys;d=json.load(sys.stdin);print('st=%s mode=%s mission=%s life=%s'%(d['state'],d['mode'],d['mission'],[s['life'] for s in d['slots']]))" 2>/dev/null || echo st=?
