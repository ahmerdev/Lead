"""Friendly 404 / 500 pages. They never show routes, settings or code, even if DEBUG is on by mistake."""
from django.http import HttpResponse, HttpResponseNotFound, HttpResponseServerError
from django.template import loader


def _render(template_name, request=None):
    # Plain render without context processors, so an error page can never fail because of the page that failed.
    return loader.get_template(template_name).render({}, None)


def page_not_found(request, exception=None):
    return HttpResponseNotFound(_render('404.html'))


def server_error(request):
    try:
        return HttpResponseServerError(_render('500.html'))
    except Exception:
        return HttpResponse('Something went wrong on our side. Please try again in a moment.', status=500,
                            content_type='text/plain')
