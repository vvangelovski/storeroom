"""Optional DRF serializer. Supply trusted tenant, target and policy in context."""

from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from .. import api
from .. import documents as d


class Publication(serializers.Serializer):
    file = serializers.FileField(write_only=True, allow_empty_file=True)
    request_id = serializers.CharField(max_length=128, write_only=True)
    expected = serializers.IntegerField(min_value=0, write_only=True)
    number = serializers.IntegerField(read_only=True)

    def create(self, validated_data):
        file = validated_data["file"]
        try:
            return api.publish(
                self.context["tenant"],
                self.context["key"],
                file,
                expected=validated_data["expected"],
                request=validated_data["request_id"],
                filename=file.name,
                authorize=self.context["authorize"],
            )
        except PermissionError:
            raise PermissionDenied from None
        except (ValueError, d.Conflict, d.Unverified):
            raise serializers.ValidationError("Invalid or conflicting upload") from None
