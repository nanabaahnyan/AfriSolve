from rest_framework import serializers
from .models import Problem, Application, Message, Escrow, EscrowTransaction, Milestone, DeveloperRating
from users.serializers import PublicUserSerializer


class ProblemSerializer(serializers.ModelSerializer):
    poster_details = PublicUserSerializer(source='poster', read_only=True)
    assigned_developer_details = PublicUserSerializer(source='assigned_developer', read_only=True)
    current_progress = serializers.SerializerMethodField()
    assigned_team_name = serializers.SerializerMethodField()

    class Meta:
        model = Problem
        fields = '__all__'
        read_only_fields = ('poster', 'assigned_developer', 'status')

    def get_current_progress(self, obj):
        return obj.current_progress

    # Name of the team the assigned developer belongs to, if any.
    def get_assigned_team_name(self, obj):
        if not obj.assigned_developer:
            return None
        from teams.models import TeamMembership
        membership = TeamMembership.objects.filter(
            developer=obj.assigned_developer,
            team__status='active'
        ).select_related('team').first()
        return membership.team.name if membership else None


class ApplicationSerializer(serializers.ModelSerializer):
    developer_details = PublicUserSerializer(source='developer', read_only=True)
    problem_details = ProblemSerializer(source='problem', read_only=True)

    class Meta:
        model = Application
        fields = '__all__'
        read_only_fields = ('developer', 'status')


class DeveloperRatingSerializer(serializers.ModelSerializer):
    poster_details = PublicUserSerializer(source='poster', read_only=True)
    developer_details = PublicUserSerializer(source='developer', read_only=True)

    class Meta:
        model = DeveloperRating
        fields = ('id', 'problem', 'poster', 'poster_details', 'developer', 'developer_details',
                   'score', 'comment', 'created_at', 'updated_at')
        read_only_fields = ('problem', 'poster', 'developer', 'created_at', 'updated_at')

    def validate_score(self, value):
        if not (1 <= value <= 5):
            raise serializers.ValidationError("Score must be between 1 and 5.")
        return value


class MessageSerializer(serializers.ModelSerializer):
    sender_details = PublicUserSerializer(source='sender', read_only=True)
    reply_to_details = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = ('id', 'problem', 'sender', 'sender_details', 'content', 'attachment', 'created_at', 'is_read', 'reply_to', 'reply_to_details')
        read_only_fields = ('sender', 'sender_details', 'created_at', 'is_read', 'problem', 'reply_to_details')

    def get_reply_to_details(self, obj):
        if obj.reply_to:
            return {
                'id': obj.reply_to.id,
                'content': obj.reply_to.content[:100],  # Short snippet
                'sender_username': obj.reply_to.sender.username
            }
        return None

    def validate(self, attrs):
        if not attrs.get('content') and not attrs.get('attachment'):
            raise serializers.ValidationError("A message needs text content or an attachment.")
        return attrs


class MilestoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = Milestone
        fields = '__all__'
        read_only_fields = (
            'status', 'submitted_at', 'confirmed_at', 'confirmed_by',
            'github_sync_status', 'github_fork_url', 'github_synced_at', 'github_sync_error',
        )


class EscrowTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = EscrowTransaction
        fields = '__all__'
        read_only_fields = ('escrow', 'milestone', 'amount', 'paystack_reference', 'status', 'created_at')


class EscrowSerializer(serializers.ModelSerializer):
    proposed_by_details = PublicUserSerializer(source='proposed_by', read_only=True)
    problem_details = ProblemSerializer(source='problem', read_only=True)
    transactions = EscrowTransactionSerializer(many=True, read_only=True)
    remaining_available = serializers.SerializerMethodField()
    # amount_funded/amount_released are @property on the model, not real fields — must be declared explicitly to appear in output.
    amount_funded = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    amount_released = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = Escrow
        fields = '__all__'
        read_only_fields = (
            'problem', 'status', 'proposed_by',
            'completed_at', 'transactions',
        )

    def get_remaining_available(self, obj):
        return obj.remaining_available()

