"""Small declarative vocabulary; templates never execute Python or Jinja."""
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation

TOKEN = re.compile(r'\{\{\s*([a-z][a-z0-9_.:-]*)\s*\}\}')
KEY = re.compile(r'^[a-z][a-z0-9_-]{0,59}$')
INVALID_XML = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
PAYMENTS = ('housinganywhere', 'flatio', 'spotahome', 'transfer', 'direct_debit', 'other')
# key: (label, type, choices/min/max). This is an allowlist, not arbitrary attributes.
VARIABLES = {
    'document.subject': ('Asunto revisado', 'text', 180),
    'document.object': ('Objeto del arrendamiento revisado', 'text', 500),
    'document.reference': ('Referencia documental', 'text', 180),
    'document.details': ('Hechos y observaciones revisados', 'text', 2000),
    'document.period_start': ('Inicio del periodo revisado', 'date', None),
    'document.period_end': ('Fin del periodo revisado', 'date', None),
    'document.due_date': ('Fecha límite propuesta', 'date', None),
    'document.amount': ('Importe documental revisado', 'money', None),
    'document.updated_rent': ('Nueva renta propuesta', 'money', None),
    'document.deposit_return': ('Devolución de fianza propuesta', 'money', None),
    'document.deductions': ('Deducciones propuestas', 'money', None),
    'document.original_date': ('Fecha del contrato original', 'date', None),
    'document.effective_date': ('Fecha de efectos propuesta', 'date', None),
    'document.new_end': ('Nueva fecha final propuesta', 'date', None),
    'document.duration': ('Duración propuesta en texto', 'text', 100),
    'document.cadastral': ('Referencia catastral revisada', 'text', 60),
    'document.inventory': ('Relación de inventario revisada', 'text', 2000),
    'tenant.name': ('Inquilino', 'text', 180), 'tenant.document': ('Identificación', 'text', 60),
    'tenant.address': ('Domicilio del inquilino', 'text', 300),
    'tenant.email': ('Correo del inquilino', 'text', 254),
    'booking.origin': ('Procedencia de reserva', 'text', 80),
    'booking.start': ('Inicio pactado', 'date', None), 'booking.end': ('Fin pactado', 'date', None),
    'property.address': ('Dirección del inmueble', 'text', 300),
    'room.code': ('Habitación', 'text', 60),
    'landlord.name': ('Arrendador revisado', 'text', 180),
    'landlord.document': ('Identificación arrendador', 'text', 60),
    'landlord.email': ('Contacto de privacidad revisado', 'text', 254),
    'signed.date': ('Fecha de firma', 'date', None), 'signed.place': ('Lugar de firma', 'text', 120),
    'terms.rent': ('Renta pactada', 'money', None), 'terms.deposit': ('Fianza pactada', 'money', None),
    'terms.currency': ('Moneda', 'choice', ('EUR',)),
    'payment.initial': ('Pago inicial', 'choice', PAYMENTS),
    'payment.monthly': ('Mensualidades', 'choice', PAYMENTS),
    'payment.deposit': ('Constitución de fianza', 'choice', PAYMENTS),
    'payment.day': ('Día de pago', 'integer', (1, 31)),
    'conditions.notice_days': ('Preaviso en días', 'integer', (0, 365)),
    'conditions.utilities': ('Suministros', 'choice', ('included', 'excluded', 'limited')),
    'conditions.utilities_limit': ('Límite pactado de suministros', 'money', None),
    'conditions.cleaning': ('Limpieza pactada', 'text', 500),
    'conditions.bathroom': ('Baño', 'choice', ('private', 'shared')),
    'conditions.pets': ('Condición sobre mascotas', 'boolean', None),
    'conditions.smoking': ('Condición sobre fumar', 'boolean', None),
    'conditions.registration': ('Incluir texto de empadronamiento en el borrador', 'boolean', None),
    'conditions.notes': ('Condiciones particulares revisadas', 'text', 2000),
}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def key(value):
    require(isinstance(value, str) and KEY.fullmatch(value), 'Identificador no válido.')
    return value


def value_for(name, value):
    require(name in VARIABLES, 'Variable no autorizada: ' + name)
    label, kind, constraint = VARIABLES[name]
    if value is None or value == '':
        return None
    require(isinstance(value, (str, int, bool)), 'Tipo no válido: ' + label)
    text = str(value).strip()
    require(not INVALID_XML.search(text), 'Carácter no válido.')
    if kind == 'text':
        require(len(text) <= constraint and '{{' not in text and '}}' not in text, 'Texto no válido: ' + label)
        return text
    if kind == 'date':
        try:
            parsed = date.fromisoformat(text)
            require(parsed.isoformat() == text, 'Fecha ISO requerida.')
            return text
        except ValueError:
            raise ValueError('Fecha no válida: ' + label) from None
    if kind == 'money':
        try:
            amount = Decimal(text)
            require(amount.is_finite() and 0 <= amount <= Decimal('999999999.99') and amount == amount.quantize(Decimal('.01')), 'Importe no válido: ' + label)
            return format(amount, '.2f')
        except InvalidOperation:
            raise ValueError('Importe no válido: ' + label) from None
    if kind == 'integer':
        require(not isinstance(value, bool) and re.fullmatch(r'\d+', text), 'Entero requerido: ' + label)
        number = int(text)
        require(constraint[0] <= number <= constraint[1], 'Valor fuera de rango: ' + label)
        return number
    if kind == 'boolean':
        require(type(value) is bool or value in ('true', 'false'), 'Booleano requerido: ' + label)
        return value is True or value == 'true'
    require(text in constraint, 'Opción no válida: ' + label)
    return text


def config(data):
    require(isinstance(data, dict) and not set(data) - {'selection', 'values'}, 'Configuración no válida.')
    choices, values = data.get('selection', {}), data.get('values', {})
    require(isinstance(choices, dict) and isinstance(values, dict), 'Selección no válida.')
    for name, choice in choices.items():
        key(name)
        require(choice is False or isinstance(choice, str), 'Variante no válida.')
        if isinstance(choice, str):
            key(choice)
    return {'selection': choices, 'values': {n: value_for(n, v) for n, v in values.items()}}


def text_tokens(text):
    require(isinstance(text, str) and len(text) <= 6000, 'Bloque de texto demasiado largo.')
    require(not INVALID_XML.search(text), 'Carácter XML no válido.')
    residue = TOKEN.sub('', text)
    require('{{' not in residue and '}}' not in residue, 'Marcador no válido.')
    for token in TOKEN.findall(text):
        if token.startswith(('ref:', 'annex:')):
            key(token.split(':', 1)[1])
        else:
            require(token in VARIABLES, 'Variable no autorizada: ' + token)


def validate_payload(kind, payload):
    require(isinstance(payload, dict), 'Contenido estructurado requerido.')
    if kind == 'family':
        require(not set(payload) - {'slots', 'required_variables', 'synthetic', 'master_hash'}, 'Campo de familia no reconocido.')
        if payload.get('master_hash'):
            require(isinstance(payload['master_hash'], str) and re.fullmatch('[a-f0-9]{64}', payload['master_hash']), 'Maestra no válida.')
        require(payload.get('synthetic') is True, 'D2 solo admite familias sintéticas.')
        slots = payload.get('slots', [])
        require(isinstance(slots, list) and 1 <= len(slots) <= 60, 'Se requieren entre 1 y 60 posiciones.')
        seen, orders = set(), set()
        for slot in slots:
            require(isinstance(slot, dict) and not set(slot) - {'key', 'required', 'order', 'annex', 'default'}, 'Posición no válida.')
            name = key(slot.get('key'))
            require(name not in seen and type(slot.get('order')) is int and slot['order'] >= 0 and slot['order'] not in orders, 'Posición duplicada o sin orden.')
            require(type(slot.get('required')) is bool and type(slot.get('annex', False)) is bool, 'Obligatoriedad no válida.')
            if slot.get('default'):
                key(slot['default'])
            seen.add(name); orders.add(slot['order'])
        required = payload.get('required_variables', [])
        require(isinstance(required, list) and all(n in VARIABLES for n in required), 'Variable obligatoria desconocida.')
    else:
        require(kind == 'clause' and not set(payload) - {'blocks', 'requires', 'excludes', 'provenance'}, 'Campo de cláusula no reconocido.')
        provenance = payload.get('provenance', {})
        require(isinstance(provenance, dict) and len(canonical(provenance)) <= 20000, 'Procedencia no válida.')
        blocks = payload.get('blocks', [])
        require(isinstance(blocks, list) and 1 <= len(blocks) <= 40, 'Bloques requeridos (máximo 40).')
        meaningful = False
        for block in blocks:
            require(isinstance(block, dict), 'Bloque no válido.')
            if block.get('type') in ('paragraph', 'signatures'):
                require(set(block) == {'type', 'text'}, 'Bloque no válido.')
                text_tokens(block['text']); meaningful |= bool(block['text'].strip())
            elif block.get('type') == 'table':
                require(set(block) == {'type', 'rows'} and isinstance(block['rows'], list) and 1 <= len(block['rows']) <= 30, 'Tabla no válida.')
                require(isinstance(block['rows'][0], list), 'Fila no válida.')
                width = len(block['rows'][0])
                require(1 <= width <= 6, 'Tabla demasiado ancha.')
                for row in block['rows']:
                    require(isinstance(row, list) and len(row) == width, 'Tabla irregular.')
                    for cell in row:
                        text_tokens(cell)
                meaningful = True
            else:
                require(block == {'type': 'page_break'}, 'Tipo de bloque no permitido.')
        require(meaningful, 'No se admiten cláusulas vacías.')
        for rule in ('requires', 'excludes'):
            items = payload.get(rule, [])
            require(isinstance(items, list) and len(items) <= 60, 'Reglas no válidas.')
            for item in items:
                require(isinstance(item, str) and len(item.split(':')) <= 2, 'Dependencia no válida.')
                for part in item.split(':'):
                    key(part)
    require(len(canonical(payload)) <= 100000, 'Contenido demasiado grande.')
    return payload
