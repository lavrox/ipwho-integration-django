import dataclasses

from django.http import HttpResponseRedirect, JsonResponse
from django.urls import path
from django.utils.decorators import method_decorator
from django.views import View

from ipwho_django import allow_countries, block_countries


def show(request):
    info = getattr(request, "ipwho", None)
    return JsonResponse(dataclasses.asdict(info) if info else {})


async def show_async(request):
    return show(request)


@method_decorator(block_countries(["DE"]), name="dispatch")
class BlockedView(View):
    def get(self, request):
        return show(request)


class AsyncView(View):
    async def get(self, request):
        return show(request)


# The form the README says not to use.
@method_decorator(block_countries(["DE"]), name="dispatch")
class AsyncDispatchView(View):
    async def get(self, request):
        return show(request)


urlpatterns = [
    path("", show),
    path("health", show),
    path("blocked", block_countries(["de"])(show)),
    path("legal", block_countries(["DE"], status=451)(show)),
    path("other", block_countries(["FR"])(show)),
    path("custom", block_countries(["DE"], on_block=lambda request: HttpResponseRedirect("/sorry"))(show)),
    path("eu", allow_countries(["DE", "FR"])(show)),
    path("au", allow_countries(("AU",))(show)),
    path("lenient", allow_countries(["AU"])(block_countries(["DE"])(show))),
    path("strict", block_countries(["DE"], unknown="block")(show)),
    path("class", BlockedView.as_view()),
    path("class-async-dispatch", AsyncDispatchView.as_view()),
    path("class-async", block_countries(["DE"])(AsyncView.as_view())),
    path("async", show_async),
    path("async-blocked", block_countries(["DE"])(show_async)),
    path("async-au", allow_countries(["AU"])(show_async)),
    path("async-other", block_countries(["FR"])(show_async)),
]
