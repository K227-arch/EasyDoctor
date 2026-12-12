from django.db import models


class TranslationCache(models.Model):
    source_text = models.TextField()
    target_language = models.CharField(max_length=3)
    translated_text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['source_text', 'target_language'],
                name='translation_cache_unique',
            )
        ]

    def __str__(self):
        return f'{self.target_language}: {self.source_text[:50]}'
