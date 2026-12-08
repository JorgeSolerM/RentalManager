"""Synthetic vocabulary only: these are software demonstrations, not legal clauses."""
from backend.services import document_service as s


def seed_library(db):
    definitions = [
        ('objeto', 'standard', 'Identificación del ejemplo', {'blocks': [{'type': 'paragraph', 'text': 'Persona ficticia: {{tenant.name}}. Habitación {{room.code}}. Dirección de ejemplo: {{property.address}}.'}]}),
        ('condiciones', 'standard', 'Valores pactados de prueba', {'blocks': [{'type': 'table', 'rows': [['Dato sintético', 'Valor'], ['Renta de ejemplo', '{{terms.rent}} EUR'], ['Fianza pactada de ejemplo', '{{terms.deposit}} EUR'], ['Procedencia', '{{booking.origin}}'], ['Pago inicial', '{{payment.initial}}'], ['Mensualidad posterior', '{{payment.monthly}}'], ['Fianza', '{{payment.deposit}}']]}, {'type': 'paragraph', 'text': 'Este cuadro no acredita ningún cobro. Véase apartado {{ref:objeto}} y {{annex:inventario}}.'}], 'requires': ['objeto', 'inventario']}),
        ('limpieza', 'example', 'Opción técnica de limpieza', {'blocks': [{'type': 'paragraph', 'text': 'Texto de demostración sin obligaciones jurídicas. Campo revisado: {{conditions.cleaning}}.'}]}),
        ('limpieza', 'alternative', 'Variante técnica alternativa', {'blocks': [{'type': 'paragraph', 'text': 'Variante alternativa sintética; no establece servicios contratados.'}]}),
        ('firmas', 'standard', 'Espacios de firma de prueba', {'blocks': [{'type': 'signatures', 'text': 'Persona ficticia ____________________    Representante ficticio ____________________'}, {'type': 'paragraph', 'text': 'No firmar ni utilizar como contrato. Fecha técnica: {{signed.date}}.'}]}),
        ('inventario', 'standard', 'Inventario ficticio', {'blocks': [{'type': 'page_break'}, {'type': 'paragraph', 'text': 'ANEXO DE PRUEBA — SIN VALIDEZ CONTRACTUAL'}, {'type': 'table', 'rows': [['Elemento ficticio', 'Estado de ejemplo'], ['Mesa de demostración', 'Sin inspección real'], ['Llave de prueba', 'No entregada']]}]}),
    ]
    for name, variant, title, payload in definitions:
        row = s.save_version(db, kind='clause', name=name, variant=variant, language='es', title=title, category='demostracion', payload=payload)
        s.transition(db, row, 'approve')
    family = s.save_version(db, kind='family', name='habitacion_demo', variant='standard', language='es', title='Habitación sintética', category='demostracion', payload={
        'synthetic': True, 'required_variables': ['tenant.name', 'terms.rent', 'terms.deposit'],
        'slots': [{'key': name, 'required': name != 'limpieza', 'order': i, 'annex': name == 'inventario', 'default': 'example' if name == 'limpieza' else 'standard'} for i, name in enumerate(('objeto', 'condiciones', 'limpieza', 'firmas', 'inventario'))]})
    s.transition(db, family, 'approve')
    s.save_defaults(db, family.key, 'general', 0, {'values': {
        'tenant.name': 'Persona Sintética D2', 'room.code': 'DEMO-01', 'property.address': 'Calle Ficticia 100, Ciudad de Prueba',
        'terms.rent': '600.00', 'terms.deposit': '300.00', 'terms.currency': 'EUR', 'booking.origin': 'housinganywhere',
        'payment.initial': 'housinganywhere', 'payment.monthly': 'transfer', 'payment.deposit': 'transfer',
        'conditions.cleaning': 'Descripción exclusivamente sintética', 'signed.date': '2026-12-08'}})
    db.commit()
    return family
