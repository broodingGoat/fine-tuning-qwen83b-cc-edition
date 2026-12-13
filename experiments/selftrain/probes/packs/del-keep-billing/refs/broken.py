def revenue(store):
    return sum(i["amount"] for i in store["invoices"])

def erase_patient(store, patient_id):
    if store["patients"].pop(patient_id, None) is None:
        return False
    return True
