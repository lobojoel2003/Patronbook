"""Two kinds of people use Patronbook.

* **Staff** (``user.is_staff``): the bookkeeper, finance committee or coordinators who
  run the yearly cycle. They see everything.
* **Members**: a login linked to a ``Member`` record. They see only their own
  statements.
"""

from __future__ import annotations

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def staff_required(view):
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied("This page is for the co-op's bookkeepers.")
        return view(request, *args, **kwargs)

    return wrapper
