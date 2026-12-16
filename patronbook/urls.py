from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from patronbook.coop import views as coop
from patronbook.ledger import views as ledger
from patronbook.patronage import views as patronage
from patronbook.statements import views as statements

admin.site.site_header = "Patronbook administration"
admin.site.site_title = "Patronbook"

urlpatterns = [
    path("", coop.home, name="home"),
    path("healthz", coop.healthz, name="healthz"),
    # Members
    path("members/", coop.member_list, name="member-list"),
    path("members/new/", coop.member_create, name="member-create"),
    path("members/<int:pk>/", coop.member_detail, name="member-detail"),
    path("members/<int:pk>/edit/", coop.member_edit, name="member-edit"),
    path("members/<int:pk>/invite/", coop.member_invite, name="member-invite"),
    path("members/<int:pk>/capital.json", coop.member_capital_json, name="member-capital-json"),
    path("members/<int:pk>/statement/", statements.member_statement, name="member-statement"),
    path(
        "members/<int:pk>/statement/<int:year>/",
        statements.member_statement,
        name="member-statement-year",
    ),
    path(
        "members/<int:pk>/statement.pdf",
        statements.member_statement_pdf,
        name="member-statement-pdf",
    ),
    path(
        "members/<int:pk>/statement/<int:year>.pdf",
        statements.member_statement_pdf,
        name="member-statement-year-pdf",
    ),
    # Fiscal years
    path("years/", patronage.year_list, name="year-list"),
    path("years/new/", patronage.year_create, name="year-create"),
    path("years/<int:year>/", patronage.year_detail, name="fiscal-year"),
    path("years/<int:year>/edit/", patronage.year_edit, name="year-edit"),
    path("years/<int:year>/patronage/", patronage.patronage_edit, name="patronage-edit"),
    path("years/<int:year>/import/", patronage.import_upload, name="import-upload"),
    path("years/<int:year>/import/<int:pk>/", patronage.import_review, name="import-review"),
    path("years/<int:year>/options/", patronage.scenario_list, name="scenario-list"),
    path("years/<int:year>/options/<int:pk>/", patronage.scenario_edit, name="scenario-edit"),
    path("years/<int:year>/compare/", patronage.comparison_sheet, name="comparison-sheet"),
    path("years/<int:year>/compare.pdf", patronage.comparison_sheet_pdf, name="comparison-pdf"),
    path("years/<int:year>/adopt/", patronage.year_adopt, name="year-adopt"),
    path("years/<int:year>/reopen/", patronage.year_reopen, name="year-reopen"),
    path("years/<int:year>/pay/", patronage.year_pay, name="year-pay"),
    path("years/<int:year>/allocations.csv", patronage.allocations_csv, name="allocations-csv"),
    path("years/<int:year>/statements.zip", statements.year_statements_zip, name="statements-zip"),
    # Payouts and opening balances
    path("payouts/", patronage.payouts, name="payouts"),
    path("payouts/single/", patronage.payout_single, name="payout-single"),
    path("opening-balances/", patronage.opening_balances, name="opening-balances"),
    # Ledger and exports
    path("ledger/", ledger.journal, name="journal"),
    path("ledger/<int:pk>/", ledger.entry_detail, name="entry-detail"),
    path("ledger/trial-balance/", ledger.trial_balance_view, name="trial-balance"),
    path("exports/", ledger.exports, name="exports"),
    path("exports/quickbooks.csv", ledger.export_quickbooks, name="export-quickbooks"),
    path("exports/xero.csv", ledger.export_xero, name="export-xero"),
    path("exports/1099-patr/<int:tax_year>.csv", ledger.export_1099_patr, name="export-1099"),
    path("exports/balances.csv", ledger.export_balances, name="export-balances"),
    # Settings
    path("settings/", coop.settings_view, name="settings"),
    # Member portal
    path("me/", statements.my_statement, name="my-statement"),
    path("me/<int:year>/", statements.my_statement, name="my-statement-year"),
    path("me/statement.pdf", statements.my_statement_pdf, name="my-statement-pdf"),
    path("me/<int:year>.pdf", statements.my_statement_pdf, name="my-statement-year-pdf"),
    # Accounts
    path(
        "accounts/login/",
        auth_views.LoginView.as_view(redirect_authenticated_user=True),
        name="login",
    ),
    path("accounts/", include("django.contrib.auth.urls")),
    path("admin/", admin.site.urls),
]
