from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render

from audit.services import log_action
from products.models import Product

from .pdf import generate_passport_pdf
from .sections import SECTIONS, SECTION_KEYS
from .services import build_passport_context


def owned_product(request, pk):
    return get_object_or_404(Product, pk=pk, owner=request.user)


@login_required
def passport_page(request, pk):
    product = owned_product(request, pk)
    context = build_passport_context(product)
    context["sections"] = SECTIONS
    return render(request, "passports/passport.html", context)


@login_required
def passport_pdf(request, pk):
    product = owned_product(request, pk)
    if request.method == "POST":
        selected = [s for s in request.POST.getlist("sections") if s in SECTION_KEYS]
        if not selected:
            messages.error(request, "Choose at least one section to include in the PDF.")
            return redirect("passports:pdf", pk=pk)
        from .services import build_passport_context as build_ctx

        from django.urls import reverse

        passport_url = request.build_absolute_uri(reverse("passports:page", args=[product.pk]))
        buffer = generate_passport_pdf(product, selected, context=build_ctx(product), passport_url=passport_url)
        log_action(request.user, "passport.pdf", product, {"sections": selected})
        filename = f"sealit-passport-{product.pk}.pdf"
        return FileResponse(buffer, as_attachment=True, filename=filename, content_type="application/pdf")
    return render(request, "passports/pdf_options.html", {
        "product": product, "sections": SECTIONS,
    })
