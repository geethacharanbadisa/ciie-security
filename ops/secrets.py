"""Which columns nobody gets to see, whatever page shows the tables of the database: the SQL console and Repairs."""

import re

SECRET_COLUMN = re.compile(r"^password$|secret|token|^session_(key|data)$|^(text|html)_body$", re.I)  # an email can have a code in it
