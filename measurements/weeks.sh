#!/bin/bash
cd "$(dirname "$0")"
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
mkdir -p raw/weeks
for d in $(grep -o 'dates/[0-9]*' raw/dates.html | cut -d/ -f2 | awk '$1>=20250101'); do
  [ -s raw/weeks/$d.html ] || { curl -s -A "$UA" -o raw/weeks/$d.html "https://data.epo.org/publication-server/rest/v1.2/publication-dates/$d/patents"; sleep 3; }
done
