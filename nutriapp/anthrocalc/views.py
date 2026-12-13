import csv
import datetime
import logging
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.manager import BaseManager
from django.forms import formset_factory
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template import context
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.timezone import now
from django.views import View
from django.views.generic import ListView, TemplateView
from django.views.generic.detail import DetailView
from django.views.generic.edit import CreateView, DeleteView, UpdateView

from .forms import (
    CommunityForm,
    EnvironmentMetricCreateForm,
    EnvironmentMetricForm,
    MassMeasurementHeaderForm,
    MassMeasurementRowForm,
    MetricForm,
    PatientForm,
    VisitForm,
    jornadas_for_patient,
)
from .models import *
from .patient_search import filter_patients_by_text
from .person_utils import (
    calculate_age_at_date,
    fetch_historical_metrics,
    fetch_metrics_from_visits,
    format_age_days,
    format_age_full,
    format_age_years_months,
    get_nutritional_status,
)

logger = logging.getLogger(__name__)


@method_decorator(login_required, name="dispatch")
class ExportableListView(ListView):
    template_name = "anthrocalc/generic_list.html"
    table_fields = []  # List of (field_name, label) tuples
    title = ""
    new_url_name = ""
    edit_url_name = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["fields"] = [f[0] for f in self.table_fields]
        context["labels"] = [f[1] for f in self.table_fields]
        context["title"] = self.title
        if self.new_url_name:
            context["new_url"] = reverse(self.new_url_name)
        context["edit_url_name"] = self.edit_url_name
        return context

    def get(self, request, *args, **kwargs):
        if request.GET.get("export") == "csv":
            return self.export_csv()
        return super().get(request, *args, **kwargs)

    def export_csv(self):
        """Return an HTTP CSV response containing all items in the queryset formatted according to ``table_fields``."""
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="{self.model.__name__.lower()}_list.csv"'
        )

        writer = csv.writer(response)
        writer.writerow([f[1] for f in self.table_fields])

        for obj in self.get_queryset():
            row = []
            for field, label in self.table_fields:
                val = obj
                for part in field.replace("__", ".").split("."):
                    val = getattr(val, part, "")
                if callable(val):
                    try:
                        val = val()
                    except:
                        pass
                row.append(val)
            writer.writerow(row)
        return response


# Views for Patients


class PatientList(ExportableListView):
    model = Patient
    template_name = "anthrocalc/patient_list.html"
    title = "Niños registrados"
    table_fields = [
        ("id", "ID"),
        ("code", "Código"),
        ("name", "Nombre"),
        ("dob", "Fecha de Nacimiento"),
        ("family__community__name", "Comunidad"),
        ("family__responsible_name", "Familia"),
        ("measurement_count", "Mediciones"),
    ]
    new_url_name = "patients:new"
    edit_url_name = "patients:edit"

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("family", "family__community")
            .annotate(measurement_count=Count("visit__metric"))
        )
        community_id = self.request.GET.get("community")
        if community_id:
            qs = qs.filter(family__community_id=community_id)
        return filter_patients_by_text(qs, self.request.GET.get("q"))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["communities"] = Community.objects.all()
        context["selected_community"] = self.request.GET.get("community", "")
        context["q"] = self.request.GET.get("q", "")
        return context


@method_decorator(login_required, name="dispatch")
class PatientDetail(DetailView):
    model = Patient

    def get_context_data(self, **kwargs):
        """Return template context data containing chronological visits, calculated nutritional statuses, and measurement counts."""
        context = super().get_context_data(**kwargs)
        visits: BaseManager[Visit] = (
            Visit.objects.filter(patient=self.object)
            .order_by("date")
            .prefetch_related("metric")
        )
        context["visits"] = visits
        visits_metrics = fetch_metrics_from_visits(visits)

        measured = []
        for item in visits_metrics:
            age = calculate_age_at_date(self.object, item["visit"].date)
            item["age_str"] = format_age_full(age)
            item["is_latest_measured"] = False
            if item["metric"]:
                prev = measured[-1]["metric"] if measured else None
                item["status_info"] = get_nutritional_status(item["metric"], prev)
                measured.append(item)
            else:
                item["status_info"] = None

        if measured:
            measured[-1]["is_latest_measured"] = True

        context["visits_metrics"] = visits_metrics
        context["measurement_count"] = len(measured)
        context["latest_status_info"] = (
            measured[-1]["status_info"] if measured else None
        )
        return context


@method_decorator(login_required, name="dispatch")
class FamilyDetail(DetailView):
    model = Family
    template_name = "anthrocalc/family_detail.html"
    context_object_name = "family"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["patients"] = (
            Patient.objects.filter(family=self.object)
            .annotate(measurement_count=Count("visit__metric"))
            .order_by("name")
        )
        context["household_status"] = self.object.current_status
        return context


@method_decorator(login_required, name="dispatch")
class PatientCreation(CreateView):
    model = Patient
    form_class = PatientForm
    _FORM_QUERY_FIELDS = (
        "code",
        "name",
        "gender",
        "dob",
        "enrolled_on",
        "new_community_name",
        "family",
        "new_family_name",
        "mother_name",
        "birth_weight",
        "birth_length",
        "maternal_education",
    )

    def get_initial(self):
        """Return initial form values populated from matching GET query parameters."""
        initial = super().get_initial()
        if "community" in self.request.GET:
            initial["community"] = self.request.GET["community"]
        if self.request.method == "GET":
            for field in self._FORM_QUERY_FIELDS:
                value = self.request.GET.get(field)
                if value:
                    initial[field] = value
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["patient_matches"] = self._matching_patients()
        context.setdefault("family_matches", [])
        return context

    def form_valid(self, form):
        family_matches = self._unconfirmed_family_matches(form)
        if family_matches:
            return self.render_to_response(
                self.get_context_data(form=form, family_matches=family_matches)
            )
        return super().form_valid(form)

    def _matching_patients(self):
        """Patients whose name or code contains the GET search terms.

        Lookup stays in this view. Empty terms must not become icontains of "".
        """
        if self.request.method != "GET":
            return []
        name = (self.request.GET.get("name") or "").strip()
        code = (self.request.GET.get("code") or "").strip()
        lookup = Q()
        if name:
            lookup |= Q(name__icontains=name)
        if code:
            lookup |= Q(code__icontains=code)
        if not lookup:
            return []
        return list(
            Patient.objects.filter(lookup)
            .select_related("family", "family__community")
            .order_by("name", "pk")
        )

    def _unconfirmed_family_matches(self, form):
        """Existing families with this responsible name, unless creation was confirmed.

        Does not get_or_create: a second family is inserted only after confirm_new_family.
        """
        if form.cleaned_data.get("family"):
            return []
        name = (form.cleaned_data.get("new_family_name") or "").strip()
        if not name or self._new_family_confirmed():
            return []
        return list(
            Family.objects.filter(responsible_name__iexact=name)
            .select_related("community")
            .order_by("pk")
        )

    def _new_family_confirmed(self):
        flag = (self.request.POST.get("confirm_new_family") or "").strip().lower()
        return flag in {"1", "on", "true", "yes"}

    def get_success_url(self):
        return self.object.get_absolute_url()


@method_decorator(login_required, name="dispatch")
class PatientUpdate(UpdateView):
    model = Patient
    form_class = PatientForm
    success_url = reverse_lazy("patients:list")


@method_decorator(login_required, name="dispatch")
class PatientDelete(DeleteView):
    model = Patient
    success_url = reverse_lazy("patients:list")


# Views for Visits


class VisitList(ExportableListView):
    model = Visit
    title = "Listado de Visitas"
    table_fields = [
        ("id", "ID"),
        ("patient__name", "Niño"),
        ("patient__family__community__name", "Comunidad"),
        ("date", "Fecha"),
        ("notes", "Notas"),
    ]
    new_url_name = "visits:new"
    edit_url_name = "visits:edit"

    ordering = ["-date"]

    def get_queryset(self):
        qs = super().get_queryset()
        community_id = self.request.GET.get("community")
        if community_id:
            qs = qs.filter(patient__family__community_id=community_id)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["communities"] = Community.objects.all()
        context["selected_community"] = self.request.GET.get("community", "")
        return context


@method_decorator(login_required, name="dispatch")
class VisitDetail(DetailView):
    model = Visit

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["metrics"] = Metric.objects.filter(visit=self.object.id)
        context["env_metrics"] = EnvironmentMetric.objects.filter(visit=self.object.id)
        family = self.object.patient.family
        context["household_status"] = (
            family.status_as_of(self.object.date) if family else None
        )
        context["available_jornadas"] = jornadas_for_patient(self.object.patient)
        return context

    def post(self, request, *args, **kwargs):
        """Assign or unassign the current visit to a jornada based on the submitted form action.

        Displays an error message and redirects when the selected jornada does not belong to the patient's community.
        """
        self.object = self.get_object()
        if request.POST.get("action") != "assign_jornada":
            return self.get(request, *args, **kwargs)

        raw = (request.POST.get("multiple_visit") or "").strip()
        if not raw:
            self.object.multiple_visit = None
            self.object.save(update_fields=["multiple_visit"])
            messages.success(request, "Visita desasignada de jornada.")
            return redirect(self.object.get_absolute_url())

        jornada = get_object_or_404(MultipleVisit, pk=raw)
        community = self.object.patient.community
        if community is None or jornada.community_id != community.id:
            messages.error(
                request, "La jornada debe pertenecer a la comunidad del paciente."
            )
            return redirect(self.object.get_absolute_url())

        self.object.multiple_visit = jornada
        self.object.save(update_fields=["multiple_visit"])
        messages.success(request, "Visita asignada a la jornada.")
        return redirect(self.object.get_absolute_url())


@method_decorator(login_required, name="dispatch")
class VisitCreation(CreateView):
    model = Visit
    form_class = VisitForm
    success_url = reverse_lazy("visits:list")  ## TODO: redirect to new metric

    def get_success_url(self):
        return reverse("visits:detail", args=(self.object.id,))

    def get_initial(self):
        initial = super().get_initial()
        if "patient" in self.request.GET:
            initial["patient"] = self.request.GET["patient"]
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        patient_id = self.request.GET.get("patient")
        if patient_id:
            context["patient"] = Patient.objects.filter(pk=patient_id).first()
        return context

    def form_valid(self, form):
        if self.request.user.is_authenticated:
            form.instance.entered_by = self.request.user
        return super().form_valid(form)


@method_decorator(login_required, name="dispatch")
class VisitUpdate(UpdateView):
    model = Visit
    form_class = VisitForm
    success_url = reverse_lazy("visits:list")


@method_decorator(login_required, name="dispatch")
class VisitDelete(DeleteView):
    model = Visit
    success_url = reverse_lazy("visits:list")


# Views for Metrics


class MetricList(ExportableListView):
    model = Metric
    template_name = "anthrocalc/metric_list.html"
    title = "Listado de Métricas"
    table_fields = [
        ("id", "ID"),
        ("visit__patient__name", "Niño"),
        ("visit__date", "Fecha de Visita"),
        ("weight", "Peso (kg)"),
        ("height", "Altura (cm)"),
    ]
    new_url_name = "metrics:new"
    edit_url_name = "metrics:edit"
    ordering = ["-visit__date"]


@method_decorator(login_required, name="dispatch")
class MetricDetail(DetailView):
    model = Metric
    model = Metric


@method_decorator(login_required, name="dispatch")
class MetricCreation(CreateView):
    model = Metric
    form_class = MetricForm

    def get_context_data(self, **kwargs):
        """Return template context data with optional pre-fetched ``visit`` or ``patient`` objects from query parameters."""
        context = super().get_context_data(**kwargs)
        if "visit" in self.request.GET:
            try:
                context["visit"] = Visit.objects.get(id=self.request.GET["visit"])
            except Visit.DoesNotExist:
                pass
        if "patient" in self.request.GET:
            try:
                context["patient"] = Patient.objects.get(id=self.request.GET["patient"])
            except Patient.DoesNotExist:
                pass
        return context

    def get_initial(self):
        initial = super().get_initial()
        if "visit" in self.request.GET:
            visit_id = self.request.GET["visit"]
            initial["visit"] = visit_id
        if "patient" in self.request.GET:
            initial["patient"] = self.request.GET["patient"]
        return initial

    def form_valid(self, form):
        if not form.cleaned_data.get("visit"):
            patient = form.cleaned_data.get("patient")
            entered_by = (
                self.request.user if self.request.user.is_authenticated else None
            )
            visit = Visit.objects.create(
                patient=patient,
                multiple_visit=form.cleaned_data.get("multiple_visit"),
                entered_by=entered_by,
            )
            form.instance.visit = visit
        response = super().form_valid(form)
        form.save_observaciones(self.object.visit)
        return response

    def get_success_url(self):
        return reverse("visits:detail", args=(self.object.visit.id,))

    # fields = ['visit.patient', 'weight', 'height']


@method_decorator(login_required, name="dispatch")
class MetricUpdate(UpdateView):
    model = Metric
    form_class = MetricForm

    def get_queryset(self):
        return super().get_queryset().select_related("visit__patient")

    def form_valid(self, form):
        response = super().form_valid(form)
        form.save_observaciones(self.object.visit)
        return response

    def get_success_url(self):
        return reverse("visits:detail", args=(self.object.visit.id,))


@method_decorator(login_required, name="dispatch")
class MetricDelete(DeleteView):
    model = Metric
    success_url = reverse_lazy("metrics:list")


@method_decorator(login_required, name="dispatch")
class EnvironmentMetricCreation(CreateView):
    model = EnvironmentMetric
    form_class = EnvironmentMetricCreateForm

    def get_initial(self):
        initial = super().get_initial()
        if "visit" in self.request.GET:
            initial["visit"] = self.request.GET["visit"]
        return initial

    def get_success_url(self):
        return reverse("visits:detail", args=(self.object.visit.id,))


@method_decorator(login_required, name="dispatch")
class EnvironmentMetricUpdate(UpdateView):
    model = EnvironmentMetric
    form_class = EnvironmentMetricForm

    def get_success_url(self):
        return reverse("visits:detail", args=(self.object.visit.id,))


@method_decorator(login_required, name="dispatch")
class HouseholdStatusCreation(CreateView):
    model = HouseholdStatus
    fields = [
        "family",
        "recorded_at",
        "water_source",
        "sanitation_type",
        "floor_material",
        "wall_material",
        "roof_material",
        "household_income_proxy",
    ]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        family_id = self.request.GET.get("family")
        context["family"] = None
        if family_id:
            try:
                context["family"] = Family.objects.get(id=family_id)
            except (Family.DoesNotExist, ValueError):
                pass
        return context

    def get_initial(self):
        initial = super().get_initial()
        if "family" in self.request.GET:
            initial["family"] = self.request.GET["family"]
        return initial

    def get_success_url(self):
        # We don't have a direct way back to visit from family easily here without extra context
        # but usually it's created from patient detail or visit detail
        if "next" in self.request.GET:
            return self.request.GET["next"]
        return reverse("patients:list")


@method_decorator(login_required, name="dispatch")
class HouseholdStatusUpdate(UpdateView):
    model = HouseholdStatus
    fields = [
        "recorded_at",
        "water_source",
        "sanitation_type",
        "floor_material",
        "wall_material",
        "roof_material",
        "household_income_proxy",
    ]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["family"] = self.object.family
        return context

    def get_success_url(self):
        if "next" in self.request.GET:
            return self.request.GET["next"]
        return reverse("patients:list")


class LandingPageView(TemplateView):
    template_name = "anthrocalc/landing.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["contact_email"] = "code@sebastianoliva.com"
        context["patient_count"] = Patient.objects.count()
        context["visit_count"] = Visit.objects.count()
        context["metric_count"] = Metric.objects.count()
        context["community_count"] = Community.objects.count()
        return context


# Views for Communities


class CommunityList(ExportableListView):
    model = Community
    template_name = "anthrocalc/community_list.html"
    title = "Listado de Comunidades"
    table_fields = [
        ("id", "ID"),
        ("name", "Nombre"),
        ("municipality", "Municipio"),
        ("department", "Departamento"),
        ("contact_person", "Encargado / Promotor"),
    ]
    new_url_name = "communities:new"
    edit_url_name = "communities:edit"


@method_decorator(login_required, name="dispatch")
class CommunityDetail(DetailView):
    model = Community
    template_name = "anthrocalc/community_roster.html"

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        if request.GET.get("export") == "csv":
            return self.export_roster_csv()
        context = self.get_context_data(object=self.object)
        return self.render_to_response(context)

    _ROSTER_SORTS = {
        "name": ("name",),
        "dob": ("dob", "name"),
    }

    def _roster_ordering(self):
        sort = (self.request.GET.get("sort") or "name").strip().lower()
        return sort if sort in self._ROSTER_SORTS else "name"

    def get_context_data(self, **kwargs):
        """Return template context data containing the community patient roster and visit history."""
        context = super().get_context_data(**kwargs)
        community = self.object
        sort = self._roster_ordering()
        patients = (
            Patient.objects.filter(family__community=community)
            .select_related("family")
            .order_by(*self._ROSTER_SORTS[sort])
        )

        roster = []
        today = now().date()
        for patient in patients:
            visits = (
                Visit.objects.filter(patient=patient)
                .order_by("date")
                .select_related("metric")
            )
            age_info = calculate_age_at_date(patient, today)

            visits_metrics = []
            for v in visits:
                try:
                    m = v.metric
                except Metric.DoesNotExist:
                    m = None
                if m:
                    visits_metrics.append((v, m))

            prev_visit, prev_metric = (None, None)
            latest_visit, latest_metric = (None, None)

            if len(visits_metrics) >= 2:
                prev_visit, prev_metric = visits_metrics[-2]
                latest_visit, latest_metric = visits_metrics[-1]
            elif len(visits_metrics) == 1:
                latest_visit, latest_metric = visits_metrics[-1]

            status_info = get_nutritional_status(latest_metric, prev_metric)

            roster.append(
                {
                    "patient": patient,
                    "age_months": age_info.get("months"),
                    "age_str": format_age_years_months(age_info),
                    "age_full": format_age_full(age_info),
                    "age_days": format_age_days(age_info),
                    "prev_visit": prev_visit,
                    "prev_metric": prev_metric,
                    "latest_visit": latest_visit,
                    "latest_metric": latest_metric,
                    "status_info": status_info,
                }
            )

        context["roster"] = roster
        context["total_children"] = patients.count()
        context["roster_sort"] = sort
        last_mv = (
            MultipleVisit.objects.filter(community=community).order_by("-date").first()
        )
        context["last_measurement_date"] = last_mv.date if last_mv else None
        context["multiple_visits"] = MultipleVisit.objects.filter(
            community=community
        ).order_by("-date")[:10]
        return context

    def export_roster_csv(self):
        """Return a CSV attachment response containing the community roster and measurement history."""
        response = HttpResponse(content_type="text/csv")
        clean_name = self.object.name.lower().replace(" ", "_")
        response["Content-Disposition"] = (
            f'attachment; filename="comunidad_{clean_name}_listado.csv"'
        )

        writer = csv.writer(response)
        writer.writerow(
            [
                "Código",
                "Nombre del Niño",
                "Tutor / Madre",
                "Fecha de Nacimiento",
                "Edad (meses)",
                "Sexo",
                "Fecha Medición Anterior",
                "Peso Anterior (kg)",
                "Altura Anterior (cm)",
                "Fecha Última Medición",
                "Peso Última Medición (kg)",
                "Altura Última Medición (cm)",
                "WHZ",
                "WAZ",
                "HAZ",
                "Estado Nutricional",
            ]
        )

        today = now().date()
        sort = self._roster_ordering()
        patients = (
            Patient.objects.filter(family__community=self.object)
            .select_related("family")
            .order_by(*self._ROSTER_SORTS[sort])
        )
        for patient in patients:
            visits = (
                Visit.objects.filter(patient=patient)
                .order_by("date")
                .select_related("metric")
            )
            age_info = calculate_age_at_date(patient, today)
            visits_metrics = []
            for v in visits:
                try:
                    m = v.metric
                except Metric.DoesNotExist:
                    m = None
                if m:
                    visits_metrics.append((v, m))

            prev_visit, prev_metric = (None, None)
            latest_visit, latest_metric = (None, None)
            if len(visits_metrics) >= 2:
                prev_visit, prev_metric = visits_metrics[-2]
                latest_visit, latest_metric = visits_metrics[-1]
            elif len(visits_metrics) == 1:
                latest_visit, latest_metric = visits_metrics[-1]
            status_info = get_nutritional_status(latest_metric, prev_metric)

            writer.writerow(
                [
                    patient.code,
                    patient.name,
                    patient.family.responsible_name if patient.family else "",
                    patient.dob.strftime("%Y-%m-%d") if patient.dob else "",
                    age_info.get("months", ""),
                    patient.gender,
                    prev_visit.date.strftime("%Y-%m-%d") if prev_visit else "",
                    prev_metric.weight if prev_metric else "",
                    prev_metric.height if prev_metric else "",
                    latest_visit.date.strftime("%Y-%m-%d") if latest_visit else "",
                    latest_metric.weight if latest_metric else "",
                    latest_metric.height if latest_metric else "",
                    (
                        latest_metric.wfhz
                        if latest_metric and latest_metric.wfhz is not None
                        else ""
                    ),
                    (
                        latest_metric.wfaz
                        if latest_metric and latest_metric.wfaz is not None
                        else ""
                    ),
                    (
                        latest_metric.hfaz
                        if latest_metric and latest_metric.hfaz is not None
                        else ""
                    ),
                    status_info.get("status", ""),
                ]
            )
        return response


@method_decorator(login_required, name="dispatch")
class CommunityCreation(CreateView):
    model = Community
    form_class = CommunityForm
    template_name = "anthrocalc/community_form.html"
    success_url = reverse_lazy("communities:list")


@method_decorator(login_required, name="dispatch")
class CommunityUpdate(UpdateView):
    model = Community
    form_class = CommunityForm
    template_name = "anthrocalc/community_form.html"
    success_url = reverse_lazy("communities:list")


@method_decorator(login_required, name="dispatch")
class CommunityDelete(DeleteView):
    model = Community
    template_name = "anthrocalc/community_confirm_delete.html"
    success_url = reverse_lazy("communities:list")


@method_decorator(login_required, name="dispatch")
class JornadaDetail(DetailView):
    model = MultipleVisit
    template_name = "anthrocalc/jornada_detail.html"
    context_object_name = "jornada"

    def get_queryset(self):
        return MultipleVisit.objects.filter(
            community_id=self.kwargs["community_id"]
        ).select_related("community")

    def _search_results(self, query):
        if not query:
            return []
        already_on_jornada = Visit.objects.filter(
            multiple_visit=self.object
        ).values_list("patient_id", flat=True)
        return list(
            Patient.objects.filter(family__community=self.object.community)
            .exclude(pk__in=already_on_jornada)
            .filter(Q(name__icontains=query) | Q(code__icontains=query))
            .select_related("family")
            .order_by("name", "pk")
        )

    def get_context_data(self, **kwargs):
        """Return template context data with attendee visits, calculated nutritional statuses, and search results for unassigned community patients."""
        context = super().get_context_data(**kwargs)
        visits = list(
            Visit.objects.filter(multiple_visit=self.object)
            .select_related("patient", "patient__family", "metric", "entered_by")
            .order_by("patient__name")
        )
        for visit in visits:
            try:
                metric = visit.metric
            except Metric.DoesNotExist:
                metric = None
            visit.status_info = (
                get_nutritional_status(metric) if metric is not None else None
            )
        context["visits"] = visits
        query = (self.request.GET.get("q") or "").strip()
        context["query"] = query
        context["search_results"] = self._search_results(query)
        context["show_add_panel"] = self.request.GET.get("add") == "1" or bool(query)
        return context

    def post(self, request, *args, **kwargs):
        """Add a patient from the community to the jornada by creating a corresponding visit.

        Displays an error message when the patient does not belong to the jornada's community.
        """
        self.object = self.get_object()
        if request.POST.get("action") != "add_patient":
            return self.get(request, *args, **kwargs)

        # Insert-only: create a Visit for this child. Never update/delete other
        # visits or any Metric already stored on this jornada.
        patient = get_object_or_404(
            Patient.objects.select_related("family__community"),
            pk=request.POST.get("patient_id"),
        )
        community = patient.community
        if community is None or community.id != self.object.community_id:
            messages.error(
                request, "El niño debe pertenecer a la comunidad de esta jornada."
            )
            return redirect(self.object.get_absolute_url())

        _visit, created = Visit.objects.get_or_create(
            multiple_visit=self.object,
            patient=patient,
            defaults={
                "date": self.object.date,
                "entered_by": request.user if request.user.is_authenticated else None,
            },
        )
        if created:
            messages.success(request, f"Se incluyó a {patient.name} en la jornada.")
        else:
            messages.info(request, f"{patient.name} ya está en esta jornada.")
        return redirect(self.object.get_absolute_url())


@method_decorator(login_required, name="dispatch")
class CommunityMassVisit(View):
    template_name = "anthrocalc/community_mass_visit.html"

    def get_patients_data(self, community, multiple_visit=None):
        """Return patient roster data formatted for mass measurement entry in ``community``.

        When ``multiple_visit`` is given, populates saved measurements and compares against preceding visits; otherwise defaults to the latest historical visit.
        """
        patients = (
            Patient.objects.filter(family__community=community)
            .select_related("family")
            .order_by("name")
        )
        saved_by_patient = {}
        if multiple_visit is not None:
            for visit in Visit.objects.filter(
                multiple_visit=multiple_visit
            ).select_related("metric"):
                try:
                    metric = visit.metric
                except Metric.DoesNotExist:
                    metric = None
                saved_by_patient[visit.patient_id] = (visit, metric)

        data = []
        today = now().date()
        for p in patients:
            age_info = calculate_age_at_date(p, today)
            visits_with_metrics = []
            for visit in (
                Visit.objects.filter(patient=p)
                .order_by("date")
                .select_related("metric")
            ):
                try:
                    metric = visit.metric
                except Metric.DoesNotExist:
                    continue
                if metric is not None:
                    visits_with_metrics.append((visit, metric))

            saved_visit, saved_metric = saved_by_patient.get(p.id, (None, None))
            if saved_metric is not None:
                prev_visit, prev_metric = None, None
                for visit, metric in visits_with_metrics:
                    if visit.id == saved_visit.id:
                        break
                    prev_visit, prev_metric = visit, metric
                status_info = get_nutritional_status(saved_metric, prev_metric)
            else:
                status_info = None
                if visits_with_metrics:
                    prev_visit, prev_metric = visits_with_metrics[-1]
                else:
                    prev_visit, prev_metric = None, None

            data.append(
                {
                    "patient": p,
                    "age_months": age_info.get("months"),
                    "age_str": format_age_years_months(age_info),
                    "age_full": format_age_full(age_info),
                    "age_days": format_age_days(age_info),
                    "prev_visit": prev_visit,
                    "prev_metric": prev_metric,
                    "saved": saved_metric is not None,
                    "status_info": status_info,
                    "saved_metric": saved_metric,
                    "saved_visit": saved_visit,
                }
            )
        return data

    def _jornada_datetime(self, jornada_date):
        jornada_datetime = datetime.datetime.combine(jornada_date, datetime.time(12, 0))
        if settings.USE_TZ:
            from django.utils.timezone import get_current_timezone, make_aware

            try:
                jornada_datetime = make_aware(jornada_datetime, get_current_timezone())
            except Exception:
                pass
        return jornada_datetime

    def _resolve_jornada(self, community, header_cleaned, jornada_id):
        """Reuse the in-progress jornada when present; never create a duplicate mid-capture."""
        responsible_name = header_cleaned.get("responsible_name", "") or ""
        notes = header_cleaned.get("notes", "") or ""
        jornada_datetime = self._jornada_datetime(header_cleaned["date"])

        if jornada_id:
            existing = MultipleVisit.objects.filter(
                pk=jornada_id, community=community
            ).first()
            if existing is not None:
                existing.date = jornada_datetime
                existing.responsible_name = responsible_name
                existing.notes = notes or None
                existing.save(update_fields=["date", "responsible_name", "notes"])
                return existing

        return MultipleVisit.objects.create(
            community=community,
            date=jornada_datetime,
            responsible_name=responsible_name,
            notes=notes or None,
        )

    @staticmethod
    def _standing_value(standing_val):
        if standing_val == "True":
            return True
        if standing_val == "False":
            return False
        return None

    def _save_measurement_row(self, form, multiple_visit, entered_by):
        """Create or update this child's Visit+Metric on the jornada; leave other rows alone."""
        patient = Patient.objects.get(id=form.cleaned_data["patient_id"])
        row_notes = form.cleaned_data.get("notes", "") or None
        visit, created = Visit.objects.get_or_create(
            patient=patient,
            multiple_visit=multiple_visit,
            defaults={
                "date": multiple_visit.date,
                "notes": row_notes,
                "entered_by": entered_by,
            },
        )
        if not created:
            visit.date = multiple_visit.date
            visit.notes = row_notes
            if entered_by and visit.entered_by_id is None:
                visit.entered_by = entered_by
            visit.save(update_fields=["date", "notes", "entered_by"])

        defaults = {
            "weight": form.cleaned_data["weight"],
            "height": form.cleaned_data["height"],
            "standing_or_upright": self._standing_value(
                form.cleaned_data.get("standing_or_upright")
            ),
            "edema": form.cleaned_data.get("edema"),
        }
        # shortcut: MUAC is hidden on this grid, so a save that omits it must not
        # clear a value already stored. Put the column back when capture should include it.
        if form.add_prefix("muac") in form.data:
            defaults["muac"] = form.cleaned_data.get("muac")
        try:
            metric = visit.metric
        except Metric.DoesNotExist:
            metric = None
        if metric is None:
            metric = Metric(visit=visit, **defaults)
            metric.save()
        else:
            for key, value in defaults.items():
                setattr(metric, key, value)
            metric.save()
        return visit, metric

    @staticmethod
    def _row_initial_from_saved(item):
        """Return initial form dictionary data populated from saved measurement and visit records in ``item``."""
        row = {"patient_id": item["patient"].id}
        metric = item.get("saved_metric")
        visit = item.get("saved_visit")
        if metric is None or visit is None:
            return row
        row.update(
            {
                "weight": metric.weight,
                "height": metric.height,
                "standing_or_upright": (
                    "True"
                    if metric.standing_or_upright is True
                    else "False" if metric.standing_or_upright is False else ""
                ),
                "muac": metric.muac,
                "edema": metric.edema,
                "notes": visit.notes or "",
            }
        )
        return row

    def _render(
        self, request, community, header_form, formset, patients_data, jornada=None
    ):
        rows = list(zip(formset.forms, patients_data))
        return render(
            request,
            self.template_name,
            {
                "community": community,
                "header_form": header_form,
                "formset": formset,
                "rows": rows,
                "jornada": jornada,
                "jornada_id": jornada.id if jornada else "",
            },
        )

    def get(self, request, pk):
        """Render the mass measurement capture form for ``community``.

        Pre-populates existing measurements and header details when a ``jornada`` query parameter is specified.
        """
        community = get_object_or_404(Community, pk=pk)
        jornada_id = (request.GET.get("jornada") or "").strip()
        jornada = None
        if jornada_id:
            jornada = MultipleVisit.objects.filter(
                pk=jornada_id, community=community
            ).first()
        patients_data = self.get_patients_data(community, multiple_visit=jornada)

        header_initial = {
            "date": now().date(),
            "responsible_name": (
                request.user.get_full_name() or request.user.username
                if request.user.is_authenticated
                else ""
            ),
        }
        if jornada is not None:
            header_initial = {
                "date": timezone_local_date(jornada.date),
                "responsible_name": jornada.responsible_name
                or header_initial["responsible_name"],
                "notes": jornada.notes or "",
            }

        header_form = MassMeasurementHeaderForm(initial=header_initial)
        MassFormSet = formset_factory(MassMeasurementRowForm, extra=0)
        initial_rows = [self._row_initial_from_saved(item) for item in patients_data]
        formset = MassFormSet(initial=initial_rows, prefix="rows")
        return self._render(
            request, community, header_form, formset, patients_data, jornada
        )

    @staticmethod
    def _form_error_messages(form):
        found = []
        for errs in form.errors.values():
            found.extend(str(err) for err in errs)
        return found

    @staticmethod
    def _find_row_form(formset, patient_id):
        for form in formset.forms:
            raw = form.data.get(form.add_prefix("patient_id"))
            if str(raw or "").strip() == patient_id:
                return form
        return None

    def _badges_for_measurement(self, patient, visit, metric):
        """Nutritional badges for one just-saved row, including a weight-loss alert."""
        prev_metric = None
        earlier_visits = (
            Visit.objects.filter(patient=patient)
            .order_by("date")
            .select_related("metric")
        )
        for earlier in earlier_visits:
            if earlier.pk == visit.pk:
                break
            try:
                earlier_metric = earlier.metric
            except Metric.DoesNotExist:
                continue
            if earlier_metric is not None:
                prev_metric = earlier_metric
        return get_nutritional_status(metric, prev_metric)["badges"]

    def _ajax_save_row(
        self, community, header_form, formset, raw_jornada_id, save_row_id, entered_by
    ):
        """Save one child and return JSON.

        Other rows are not validated: a half-typed neighbor must not block this save.
        """
        target = self._find_row_form(formset, save_row_id)
        header_errors = (
            [] if header_form.is_valid() else self._form_error_messages(header_form)
        )
        row_errors = []
        message = ""
        if target is None:
            message = "No se encontró la fila de ese niño."
        elif not target.is_valid():
            row_errors = self._form_error_messages(target)
        elif not target.has_data():
            message = "Para guardar un niño debe ingresar peso y talla en su fila."

        if header_errors or row_errors or message:
            return JsonResponse(
                {
                    "ok": False,
                    "header_errors": header_errors,
                    "row_errors": row_errors,
                    "message": message,
                },
                status=400,
            )

        with transaction.atomic():
            jornada = self._resolve_jornada(
                community, header_form.cleaned_data, raw_jornada_id
            )
            visit, metric = self._save_measurement_row(target, jornada, entered_by)

        return JsonResponse(
            {
                "ok": True,
                "jornada_id": jornada.id,
                "jornada_url": jornada.get_absolute_url(),
                "patient_id": target.cleaned_data["patient_id"],
                "badges": self._badges_for_measurement(visit.patient, visit, metric),
            }
        )

    def post(self, request, pk):
        """Save mass measurement entries or individual patient rows for ``community``.

        An XMLHttpRequest with ``save_row`` saves that child and returns JSON.
        A normal ``save_row`` post re-renders the page. A post without ``save_row``
        saves every completed row and redirects to the jornada detail view.
        """
        community = get_object_or_404(Community, pk=pk)
        raw_jornada_id = (request.POST.get("jornada_id") or "").strip()
        header_form = MassMeasurementHeaderForm(request.POST)
        MassFormSet = formset_factory(MassMeasurementRowForm, extra=0)
        formset = MassFormSet(request.POST, prefix="rows")
        save_row_id = (request.POST.get("save_row") or "").strip()
        entered_by = request.user if request.user.is_authenticated else None

        if save_row_id and request.headers.get("x-requested-with") == "XMLHttpRequest":
            return self._ajax_save_row(
                community, header_form, formset, raw_jornada_id, save_row_id, entered_by
            )

        jornada = None
        if raw_jornada_id:
            jornada = MultipleVisit.objects.filter(
                pk=raw_jornada_id, community=community
            ).first()
        patients_data = self.get_patients_data(community, multiple_visit=jornada)

        if not (header_form.is_valid() and formset.is_valid()):
            return self._render(
                request, community, header_form, formset, patients_data, jornada
            )

        if save_row_id:
            target = None
            for form in formset.forms:
                if str(form.cleaned_data.get("patient_id")) == save_row_id:
                    target = form
                    break
            if target is None or not target.has_data():
                messages.error(
                    request,
                    "Para guardar un niño debe ingresar peso y talla en su fila.",
                )
                return self._render(
                    request, community, header_form, formset, patients_data, jornada
                )

            with transaction.atomic():
                jornada = self._resolve_jornada(
                    community, header_form.cleaned_data, raw_jornada_id
                )
                self._save_measurement_row(target, jornada, entered_by)

            # Keep other rows' typed values from this POST; refresh saved badges from DB.
            patients_data = self.get_patients_data(community, multiple_visit=jornada)
            messages.success(request, "Medición guardada.")
            return self._render(
                request, community, header_form, formset, patients_data, jornada
            )

        created_count = 0
        with transaction.atomic():
            jornada = self._resolve_jornada(
                community, header_form.cleaned_data, raw_jornada_id
            )
            for form in formset.forms:
                if form.has_data():
                    self._save_measurement_row(form, jornada, entered_by)
                    created_count += 1

        if created_count > 0:
            messages.success(
                request,
                f"Se registraron exitosamente {created_count} mediciones en la jornada para {community.name}.",
            )
        else:
            messages.info(
                request,
                f"Se creó la jornada para {community.name}, pero no se ingresaron mediciones.",
            )
        return redirect(jornada.get_absolute_url())


def timezone_local_date(value):
    """Date part of a datetime, in the active timezone when aware."""
    if value is None:
        return now().date()
    if timezone.is_aware(value):
        return timezone.localtime(value).date()
    return value.date()
