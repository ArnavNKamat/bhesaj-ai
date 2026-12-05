"""Server-side access control: login and role checks as route decorators.

These checks run on the server for every request, so hiding a menu link in
the browser is only a convenience - never the actual protection.
"""

from functools import wraps

from flask import abort, g, redirect, request, url_for


def login_required(view):
    """Redirect anonymous visitors to the login page."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapped_view


def roles_required(*allowed_roles):
    """Allow only users whose role is listed; everybody else gets HTTP 403."""

    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped_view(*args, **kwargs):
            if g.user["role"] not in allowed_roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapped_view

    return decorator
