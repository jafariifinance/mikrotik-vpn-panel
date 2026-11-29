#!/bin/sh
set -eu
journalctl --vacuum-size=450M --quiet
