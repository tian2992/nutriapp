from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.timezone import now
from django.urls import reverse

# Create your models here.


class Community(models.Model):
    """Geographical and administrative unit (village, sector, or municipality).

    Serves as the highest level of aggregation and reporting for families, patients,
    and community-wide mass measurement rounds (jornadas).
    """

    name = models.CharField(max_length=200, verbose_name="Nombre de la comunidad")
    municipality = models.CharField(
        max_length=150, blank=True, default="Rabinal", verbose_name="Municipio"
    )
    department = models.CharField(
        max_length=150, blank=True, default="Baja Verapaz", verbose_name="Departamento"
    )
    contact_person = models.CharField(
        max_length=200, blank=True, verbose_name="Líder / Promotor encargado"
    )
    notes = models.TextField(blank=True, null=True, verbose_name="Notas")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Comunidad"
        verbose_name_plural = "Comunidades"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.municipality})"

    def get_absolute_url(self):
        return reverse("communities:detail", args=[str(self.id)])


class Family(models.Model):
    """Administrative grouping unit representing a household or kinship group.

    Links related `Patient` records under a primary responsible parent or guardian
    (`responsible_name`) and associates them with a `Community` and authorized users.
    Socioeconomic conditions over time are tracked through related `HouseholdStatus` records.
    """

    responsible_name = models.TextField(null=False)
    community = models.ForeignKey(
        Community,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="families",
        verbose_name="Comunidad",
    )
    allowed_users = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="accessible_families",
        verbose_name="Usuarios con acceso",
    )

    def __str__(self):
        return self.responsible_name

    @property
    def current_status(self):
        """Most recently recorded HouseholdStatus for this family, if any."""
        return self.statuses.first()  # HouseholdStatus.Meta.ordering is -recorded_at, -id

    def status_as_of(self, reference_date):
        """HouseholdStatus that applied on reference_date (last one recorded on or before it)."""
        if reference_date is None:
            return self.current_status
        if hasattr(reference_date, "date"):
            reference_date = reference_date.date()
        return self.statuses.as_of(reference_date).first()


class WaterSource(models.Model):
    """Lookup model for household drinking and domestic water sources (e.g. piped, well, river)."""

    name = models.CharField(max_length=100, verbose_name="Fuente de agua")

    def __str__(self):
        """Return the name of the water source."""
        return self.name

    class Meta:
        verbose_name = "Fuente de agua"
        verbose_name_plural = "Fuentes de agua"


class SanitationType(models.Model):
    """Lookup model for household sanitation and latrine infrastructure types."""

    name = models.CharField(max_length=100, verbose_name="Tipo de saneamiento")

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Tipo de saneamiento"
        verbose_name_plural = "Tipos de saneamiento"


class FloorMaterial(models.Model):
    """Lookup model for dwelling floor construction materials (e.g. dirt, cement, tile)."""

    name = models.CharField(max_length=100, verbose_name="Material del piso")

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Material del piso"
        verbose_name_plural = "Materiales del piso"


class WallMaterial(models.Model):
    """Lookup model for dwelling wall construction materials (e.g. adobe, wood, concrete block)."""

    name = models.CharField(max_length=100, verbose_name="Material de la pared")

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Material de la pared"
        verbose_name_plural = "Materiales de la pared"


class RoofMaterial(models.Model):
    """Lookup model for dwelling roof construction materials (e.g. corrugated metal, tile, thatch)."""

    name = models.CharField(max_length=100, verbose_name="Material del techo")

    def __str__(self):
        """Return the name of the roof material."""
        return self.name

    class Meta:
        verbose_name = "Material del techo"
        verbose_name_plural = "Materiales del techo"


class HouseholdStatusQuerySet(models.QuerySet):
    """QuerySet providing point-in-time filtering for household living condition assessments."""

    def as_of(self, reference_date):
        """Status records effective on or before reference_date, most recent first."""
        return self.filter(recorded_at__lte=reference_date).order_by("-recorded_at", "-id")


class HouseholdStatus(models.Model):
    """A dated snapshot of a household's living conditions.

    A family accumulates one of these per time it's assessed, so conditions
    can change over the years a family is tracked. Use `Family.status_as_of`
    to get the record that applied on a given visit date, and
    `Family.current_status` for the latest known one. Never mutate a past
    record's `recorded_at` to "update" it - create a new one instead, or the
    history is lost.
    """

    INCOME_PROXY_CHOICES = (
        ("low", "Bajo"),
        ("medium", "Medio"),
        ("high", "Alto"),
    )

    family = models.ForeignKey(Family, on_delete=models.CASCADE, related_name="statuses", verbose_name="Familia")
    recorded_at = models.DateField(
        default=timezone.localdate, verbose_name="Fecha de registro", help_text="Fecha en que se observó este estado."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    water_source = models.ForeignKey(
        WaterSource, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Fuente de agua"
    )
    sanitation_type = models.ForeignKey(
        SanitationType, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Tipo de saneamiento"
    )
    floor_material = models.ForeignKey(
        FloorMaterial, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Material del piso"
    )
    wall_material = models.ForeignKey(
        WallMaterial, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Material de las paredes"
    )
    roof_material = models.ForeignKey(
        RoofMaterial, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Material del techo"
    )
    household_income_proxy = models.CharField(
        max_length=20, choices=INCOME_PROXY_CHOICES, null=True, blank=True, verbose_name="Proxy de ingresos del hogar"
    )

    objects = HouseholdStatusQuerySet.as_manager()

    def __str__(self):
        return f"Estado de hogar: {self.family.responsible_name} ({self.recorded_at})"

    class Meta:
        verbose_name = "Estado de hogar"
        verbose_name_plural = "Estados de hogar"
        ordering = ["-recorded_at", "-id"]
        indexes = [models.Index(fields=["family", "-recorded_at"])]


class Patient(models.Model):
    """Primary unit of record for longitudinal child growth and nutritional surveillance.

    Tracks individual demographic information, date of birth, baseline birth metrics,
    maternal education, and risk scores. Linked to a `Family` (and through it, a `Community`).
    All clinical check-ups (`Visit`) and physical measurements (`Metric`) attach to this model.
    """

    MATERNAL_EDUCATION_CHOICES = (
        ("none", "Ninguna"),
        ("primary", "Primaria"),
        ("secondary", "Secundaria"),
        ("higher", "Superior"),
    )
    # Real sexes for z-scores; X is the placeholder for unknown/unset.
    GENDER_CHOICES = [
        ("M", "Masculino"),
        ("F", "Femenino"),
    ]
    GENDER_PLACEHOLDER = "X"

    id = models.AutoField(primary_key=True)
    # id — if blank on input, autogenerated on save when empty (see patient_codes).
    code = models.CharField(max_length=50, blank=True, verbose_name="Código")
    name = models.CharField(max_length=250, verbose_name="Nombre")

    gender = models.CharField(
        max_length=1,
        choices=[(GENDER_PLACEHOLDER, GENDER_PLACEHOLDER), *GENDER_CHOICES],
        default=GENDER_PLACEHOLDER,
        verbose_name="Sexo",
    )

    # Day of Birth
    dob = models.DateField(verbose_name="Fecha de Nacimiento")

    family = models.ForeignKey(Family, on_delete=models.SET_NULL, null=True, verbose_name="Familia")

    enrolled_on = models.DateField(
        null=True,
        blank=True,
        verbose_name="Fecha de ingreso al programa",
    )

    # New fields for Step 2
    mother_name = models.CharField(max_length=250, null=True, blank=True, verbose_name="Nombre de la madre")
    birth_weight = models.FloatField(null=True, blank=True, verbose_name="Peso al nacer (kg)")
    birth_length = models.FloatField(null=True, blank=True, verbose_name="Talla al nacer (cm)")
    maternal_education = models.CharField(
        max_length=20, choices=MATERNAL_EDUCATION_CHOICES, null=True, blank=True, verbose_name="Educación materna"
    )
    risk_score = models.FloatField(null=True, blank=True, verbose_name="Puntaje de riesgo")

    notes = models.TextField(null=True, blank=True, verbose_name="Notas")

    @property
    def community(self):
        """Return the related Community through the patient's family, if assigned."""
        return self.family.community if self.family else None

    def save(self, *args, **kwargs):
        """Save the patient instance, generating an alphanumeric patient code if not provided."""
        if not (self.code or "").strip():
            from .patient_codes import generate_patient_code

            self.code = generate_patient_code(self.community)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        """Return the URL to the detail view for this patient."""
        return reverse("patients:detail", args=[str(self.id)])

    def __str__(self):
        """Return a descriptive label combining the patient's name and family responsible name."""
        return " de ".join([self.name, self.family.responsible_name])

    # TODO: moar info


class MultipleVisit(models.Model):
    """Represents a community-wide measurement round or campaign (jornada).

    Aggregates individual child `Visit` records conducted on a specific date within a
    `Community` under the supervision of a designated coordinator (`responsible_name`).
    """

    community = models.ForeignKey(
        Community,
        on_delete=models.CASCADE,
        related_name="multiple_visits",
        verbose_name="Comunidad",
    )
    date = models.DateTimeField(default=now, verbose_name="Fecha de jornada")
    responsible_name = models.CharField(
        max_length=200, blank=True, verbose_name="Encargado de medición"
    )
    notes = models.TextField(blank=True, null=True, verbose_name="Notas de la jornada")

    class Meta:
        verbose_name = "Jornada / Visita Masiva"
        verbose_name_plural = "Jornadas / Visitas Masivas"
        ordering = ["-date"]

    def get_absolute_url(self):
        """Return the URL to the jornada detail view within its community."""
        return reverse("communities:jornada", args=[self.community_id, self.id])

    def __str__(self):
        """Return a formatted label with the community name and jornada date."""
        return f"Jornada {self.community.name} - {self.date.strftime('%Y-%m-%d')}"


# A point in time where metrics are taken
class Visit(models.Model):
    """A point-in-time clinical check-up or field measurement encounter for a Patient.

    Serves as the parent container linking quantitative physical measurements (`Metric`),
    qualitative environmental observations (`EnvironmentMetric`), and prescribed interventions
    (`Action`). May optionally belong to a community-wide `MultipleVisit` (jornada).
    """

    # def __init__(self, *args, **kwargs):
    #     super(Visit, self).__init__(*args, **kwargs)
    #
    # def __init__(self, multiple_visit, *args, **kwargs):
    #     super(Visit, self).__init__(*args, **kwargs)
    #     self.date = multiple_visit.date

    # TODO: check UTC policy
    # https://docs.djangoproject.com/en/1.10/ref/models/fields/#django.db.models.DateField.auto_now_add
    date = models.DateTimeField(default=now)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE)
    notes = models.TextField(verbose_name="Notas", null=True, blank=True)
    multiple_visit = models.ForeignKey(MultipleVisit, on_delete=models.CASCADE, null=True, blank=True)
    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="entered_visits",
        verbose_name="Registrado por",
    )

    def get_absolute_url(self):
        """Return the URL to the detail view for this visit."""
        return reverse("visits:detail", args=[str(self.id)])

    def __str__(self):
        """Return a formatted label with the patient name and visit timestamp."""
        return "{} - {}".format(self.patient.name, self.date)


METRIC_CLINICAL_FLAGS = (
    "edema",
    "diarrhea",
    "intractable_vomiting",
    "convulsions",
    "lethargy_not_alert",
    "unconsciousness",
    "hypoglycemia",
    "high_fever",
    "hypothermia",
    "severe_dehydration",
    "lower_respiratory_tract_infection",
    "severe_anemia",
    "eye_signs_vit_a",
    "skin_lesions",
)

ENVIRONMENT_YES_NO_FLAGS = (
    "breastfeeding",
    "immunization_up_to_date",
    "recent_illness",
)


class YesNoUnknownField(models.BooleanField):
    """Yes, no, or unknown tri-state boolean field stored as NULL for unknown.

    Uses `YesNoUnknownFormField` as its default form field widget to provide
    Sí / No / Sin dato options instead of Django's legacy NullBooleanField.
    """

    def __init__(self, *args, **kwargs):
        kwargs["null"] = True
        kwargs["blank"] = True
        kwargs.setdefault("default", None)
        super().__init__(*args, **kwargs)

    def formfield(self, **kwargs):
        """Return a form field configured with the YesNoUnknownFormField widget."""
        from .forms import YesNoUnknownFormField

        kwargs["form_class"] = YesNoUnknownFormField
        kwargs["required"] = False
        return models.Field.formfield(self, **kwargs)


class Metric(models.Model):
    """Quantitative physical measurements and clinical flags recorded during a Visit.

    Stores core anthropometric data (weight in kg, height in cm, MUAC in cm), clinical
    danger signs, and cached WHO growth standard z-scores (WAZ, HAZ, WHZ, BMI-for-age).
    Recalculates z-scores and infers recumbent vs. standing posture automatically on save.
    """

    weight = models.FloatField(
        verbose_name="Peso",
        validators=[MinValueValidator(0.5), MaxValueValidator(150)],
    )
    height = models.FloatField(
        verbose_name="Altura (cm)",
        validators=[MinValueValidator(20), MaxValueValidator(250)],
    )
    standing_or_upright = models.BooleanField(null=True, verbose_name="¿Fue medido de pie / parado?")

    # New clinical fields for Step 1
    muac = models.FloatField(
        null=True,
        blank=True,
        verbose_name="MUAC (cm)",
        validators=[MinValueValidator(5), MaxValueValidator(50)],
    )

    # Danger signs / Complications. Unknown is NULL, not False.
    edema = YesNoUnknownField(verbose_name="Edema")
    diarrhea = YesNoUnknownField(verbose_name="Diarrea")
    intractable_vomiting = YesNoUnknownField(verbose_name="Vómitos incoercibles")
    convulsions = YesNoUnknownField(verbose_name="Convulsiones")
    lethargy_not_alert = YesNoUnknownField(verbose_name="Letargo / No alerta")
    unconsciousness = YesNoUnknownField(verbose_name="Inconsciencia")
    hypoglycemia = YesNoUnknownField(verbose_name="Hipoglucemia")
    high_fever = YesNoUnknownField(verbose_name="Fiebre alta")
    hypothermia = YesNoUnknownField(verbose_name="Hipotermia")
    severe_dehydration = YesNoUnknownField(verbose_name="Deshidratación severa")
    lower_respiratory_tract_infection = YesNoUnknownField(
        verbose_name="Infección de las vías respiratorias bajas"
    )
    severe_anemia = YesNoUnknownField(verbose_name="Anemia severa")
    eye_signs_vit_a = YesNoUnknownField(verbose_name="Signos oculares de deficiencia de Vit A")
    skin_lesions = YesNoUnknownField(verbose_name="Lesiones cutáneas")

    # Z-score cache fields for Step 1
    wfaz = models.FloatField(null=True, blank=True, verbose_name="WAZ (Peso para la Edad)")
    hfaz = models.FloatField(null=True, blank=True, verbose_name="HAZ (Talla para la Edad)")
    wfhz = models.FloatField(null=True, blank=True, verbose_name="WHZ (Peso para la Talla)")
    bmi_age = models.FloatField(null=True, blank=True, verbose_name="BMI-AGE (Indice de Masa Corporal)")

    visit = models.OneToOneField(
        Visit, on_delete=models.CASCADE, verbose_name="Visita"
    )  # TODO: check this relationship

    def save(self, *args, **kwargs):
        """Save the metric record, inferring measurement posture and recalculating z-scores.

        When ``standing_or_upright`` is unspecified, infers recumbent posture for ages under 24 months and standing posture for 24 months or older.
        """
        from .person_utils import calculate_age_at_date, calculate_zscore_for_metric

        # A later re-save of a historical row with standing_or_upright=None will
        # change its HAZ. This does not backfill old rows.
        if self.standing_or_upright is None and self.visit_id:
            age = calculate_age_at_date(self.visit.patient, self.visit.date)
            months = age.get("months_float")
            if months is None:
                months = age.get("months")
            if months is not None:
                # Under 24 months: lying down. At 24 months and older: standing.
                self.standing_or_upright = months >= 24

        calculate_zscore_for_metric(self)
        super(Metric, self).save(*args, **kwargs)

    def get_absolute_url(self):
        """Return the URL to the detail view for this metric."""
        return reverse("metrics:detail", args=[str(self.id)])

    def __str__(self):
        """Return a summary string displaying the recorded weight and height."""
        return "weight: {} - height: {}".format(self.weight, self.height)


## A visit includes a set of metrics, given the living conditions
class EnvironmentMetric(models.Model):
    """Qualitative environmental, dietary, and health observations captured during a Visit.

    Records dietary diversity scores (0-9), infant breastfeeding status, immunization
    schedule progress, and recent illness occurrences alongside free-form clinical notes.
    """

    visit = models.ForeignKey(Visit, on_delete=models.CASCADE)

    # Per-visit observations
    dietary_diversity_score = models.IntegerField(
        null=True, blank=True, verbose_name="Puntaje de diversidad dietética (0-9)"
    )
    breastfeeding = YesNoUnknownField(verbose_name="Lactancia materna")
    immunization_up_to_date = YesNoUnknownField(verbose_name="Inmunización al día")
    recent_illness = YesNoUnknownField(verbose_name="Enfermedad reciente")
    recent_illness_type = models.CharField(
        max_length=100, null=True, blank=True, verbose_name="Tipo de enfermedad reciente"
    )
    notes = models.TextField(null=True, blank=True, verbose_name="Notas")

    def __str__(self):
        """Return a descriptive label referencing the associated visit."""
        return f"Observaciones de entorno: {self.visit}"


# Treatments or actions taken to fix the condition
class Action(models.Model):
    """Clinical intervention, treatment, or referral action taken during a Visit.

    Records specific treatments or interventions (e.g. therapeutic feeding, micronutrient
    supplementation, medical referrals, or nutritional counseling) prescribed or executed
    to improve child health outcomes.
    """

    action_type = models.TextField()
    value = models.TextField()

    visit = models.ForeignKey(Visit, on_delete=models.CASCADE)  # TODO: check this relationship
