"""Documentary catalog only. Unconfirmed families contain structure, never legal wording."""
SECTIONS={'contracts':'Contratos','supplements':'Suplementos','handover':'Entrada y salida','inventory':'Inventarios y anexos','communications':'Comunicaciones','attachments':'Documentos adjuntos'}
D6={
 'whole_home':('Vivienda completa','contracts',['Partes y representación','Identificación de la vivienda y objeto','Duración y uso','Renta y garantías','Conservación y entrega','Anexos y firmas']),
 'commercial':('Local comercial','contracts',['Partes y representación','Identificación del local y actividad','Duración','Renta, garantías y gastos','Obras, licencias y entrega','Anexos y firmas']),
 'garage':('Garaje','contracts',['Partes','Identificación de la plaza y uso','Duración','Renta y garantías','Accesos, llaves y entrega','Firmas']),
 'industrial':('Nave industrial','contracts',['Partes y representación','Identificación de la nave y actividad','Duración','Renta y garantías','Instalaciones, licencias y conservación','Entrega, anexos y firmas']),
 'seasonal':('Arrendamiento de temporada','contracts',['Partes','Objeto y causa temporal revisada','Duración y fechas','Renta y garantías','Inventario y entrega','Anexos y firmas']),
 'payment_reminder':('Recordatorio de pago','communications',['Destinatario y referencia','Periodo e importe revisados','Datos de pago pendientes de confirmar','Texto de recordatorio pendiente']),
 'nonpayment_notice':('Requerimiento de impago','communications',['Destinatario y referencia','Conceptos, periodos e importes revisados','Plazo y fundamento pendientes','Texto de requerimiento pendiente']),
 'contract_end_notice':('Aviso de finalización contractual','communications',['Destinatario y contrato de referencia','Fecha de finalización revisada','Preaviso y fundamento pendientes','Texto de comunicación pendiente']),
 'rent_update_notice':('Comunicación de actualización de renta','communications',['Destinatario y contrato de referencia','Renta vigente y nueva renta propuesta','Fuente, cálculo y fecha de efectos revisados','Texto de actualización pendiente']),
 'house_rules_notice':('Aviso de incumplimiento de convivencia','communications',['Destinatario y referencia','Hechos y fechas revisados','Norma y evidencia identificadas','Texto de comunicación pendiente']),
 'incident_notice':('Comunicación de incidencias','communications',['Destinatario y referencia','Descripción y fecha de incidencia','Actuaciones propuestas','Texto de comunicación pendiente']),
 'debt_acknowledgment':('Reconocimiento de deuda','communications',['Partes y referencia','Conceptos, periodos e importes revisados','Origen documental de los importes','Acuerdos y texto de reconocimiento pendientes','Firmas pendientes']),
 'deposit_statement':('Liquidación y devolución de fianza','communications',['Partes y contrato de referencia','Fianza pactada y datos de entrega revisados','Deducciones propuestas y procedencia','Importe de devolución revisado','Texto de liquidación pendiente']),
}
GROUPS={'contract':'contracts','extension':'supplements','amendment':'supplements','termination':'handover','key_handover':'handover','key_return':'handover','inventory':'inventory','annex':'inventory',**{k:v[1] for k,v in D6.items()}}
MONEY=('terms.rent','terms.deposit','document.amount','document.updated_rent','document.deposit_return','document.deductions')
FIELDS={
 'contracts':['tenant.name','tenant.document','landlord.name','property.address','document.object','document.original_date','booking.start','booking.end','terms.rent','terms.deposit','document.details'],
 'communications':['tenant.name','tenant.document','document.reference','document.subject','document.original_date','document.effective_date','document.period_start','document.period_end','document.due_date','terms.rent','terms.deposit','document.amount','document.updated_rent','document.deposit_return','document.deductions','document.details'],
}
def family_key(category):return ('d6_' if category in D6 else 'd4_')+category

def fields_for(category):
 if D6[category][1]=='contracts':return FIELDS['contracts']
 common=['tenant.name','tenant.document','document.reference','document.subject']
 specific={
  'payment_reminder':['document.period_start','document.period_end','document.amount','document.due_date'],
  'nonpayment_notice':['document.period_start','document.period_end','document.amount','document.due_date'],
  'contract_end_notice':['document.original_date','booking.end','document.effective_date'],
  'rent_update_notice':['terms.rent','document.updated_rent','document.effective_date'],
  'house_rules_notice':['document.effective_date'],
  'incident_notice':['document.effective_date'],
  'debt_acknowledgment':['document.period_start','document.period_end','document.amount'],
  'deposit_statement':['terms.deposit','document.deductions','document.deposit_return','document.effective_date'],
 }
 return common+specific[category]+['document.details']
