import math
from django.db import transaction
from .models import AssistanceRequest, Provider, ServiceAssignment
from .tasks import notify_insurance_company_task


def _haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine formülü ile iki koordinat arası mesafeyi km cinsinden hesaplar."""
    R = 6371  
    lat1, lon1, lat2, lon2 = map(math.radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat/2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon/2)**2
    c = 2 * math.asin(math.sqrt(a))
    return R * c


class AssistanceService:

    @classmethod
    def create_request(cls, data: dict) -> AssistanceRequest:
        return AssistanceRequest.objects.create(**data)

    @classmethod
    def find_nearest_available_provider(cls, lat: float, lon: float) -> Provider | None:
        """Verilen koordinata en yakın müsait provider'ı döndürür."""
        available = Provider.objects.filter(is_available=True)
        if not available.exists():
            return None

        nearest = None
        min_distance = float('inf')

        for provider in available:
            distance = _haversine_distance_km(lat, lon, provider.lat, provider.lon)
            if distance < min_distance:
                min_distance = distance
                nearest = provider

        return nearest

    @classmethod
    def assign_provider_atomic(cls, request_id: int, provider_id: int = None):
        """
        Race condition'ı engellemek için DB seviyesinde select_for_update kullanır.
        Sigorta bildirimi yalnızca transaction başarıyla commit edildikten sonra tetiklenir.
        """
        with transaction.atomic():
            req = AssistanceRequest.objects.select_for_update().get(id=request_id)

            if req.status != 'PENDING':
                raise ValueError(f"Request {request_id} is not in PENDING status")

            if provider_id:
                provider = Provider.objects.select_for_update().get(id=provider_id)
            else:
                provider = cls.find_nearest_available_provider(req.lat, req.lon)

            if not provider:
                raise Exception("No available provider found!")

            # Provider'ı tekrar lock'la (find_nearest'ten sonra başka işlem atamış olabilir)
            provider = Provider.objects.select_for_update().get(id=provider.id)

            if not provider.is_available:
                raise Exception("Provider is busy!")

            provider.is_available = False
            provider.save(update_fields=['is_available'])

            ServiceAssignment.objects.create(request=req, provider=provider)
            req.status = 'DISPATCHED'
            req.save(update_fields=['status'])

        # Transaction başarıyla commit edildikten SONRA sigorta bildirimi tetiklenir
        notify_insurance_company_task.delay(req.id)

    @classmethod
    def complete_request(cls, request_id: int):
        """Sadece DISPATCHED durumundaki talebi tamamlar."""
        with transaction.atomic():
            req = AssistanceRequest.objects.select_for_update().get(id=request_id)
            if req.status != 'DISPATCHED':
                raise ValueError(
                    f"Only dispatched requests can be completed. Current status: {req.status}"
                )
            req.status = 'COMPLETED'
            req.save(update_fields=['status'])

            assignment = getattr(req, 'assignment', None)
            if assignment and assignment.provider_id:
                Provider.objects.filter(id=assignment.provider_id).update(is_available=True)

    @classmethod
    def cancel_request(cls, request_id: int):
        """Talebi iptal eder. PENDING veya DISPATCHED olan talepler iptal edilebilir."""
        with transaction.atomic():
            req = AssistanceRequest.objects.select_for_update().get(id=request_id)
            if req.status not in ('PENDING', 'DISPATCHED'):
                raise ValueError(
                    f"Cannot cancel request with status: {req.status}"
                )

            old_status = req.status
            req.status = 'CANCELLED'
            req.save(update_fields=['status'])

            if old_status == 'DISPATCHED':
                assignment = getattr(req, 'assignment', None)
                if assignment and assignment.provider_id:
                    Provider.objects.filter(id=assignment.provider_id).update(
                        is_available=True
                    )
