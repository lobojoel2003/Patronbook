from patronbook.coop.models import Cooperative
from patronbook.version import build_info


def patronbook(request):
    return {
        "coop": Cooperative.load(),
        "build": build_info(),
    }
