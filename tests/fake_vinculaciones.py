"""Tabla tendedero_vinculaciones en memoria (clave userId + thingName).

Imita solo las llamadas que hace la Lambda de Alexa: query por userId (y por
userId + thingName para el registro de intentos), put_item y delete_item.
"""


class TablaVinculaciones:
    def __init__(self):
        self.items = {}  # (userId, thingName) -> item
        self.llamadas = []

    def de(self, user_id):
        """Items del usuario, como diccionario thingName -> item."""
        return {t: i for (u, t), i in self.items.items() if u == user_id}

    def query(self, KeyConditionExpression, ExpressionAttributeValues, ConsistentRead=False):
        # Todos los items del usuario, o uno solo (el registro de intentos "#intentos").
        assert KeyConditionExpression in ("userId = :u", "userId = :u AND thingName = :t"), KeyConditionExpression
        assert ConsistentRead, "la Lambda debe leer con consistencia fuerte"
        self.llamadas.append("query")
        usuario = ExpressionAttributeValues[":u"]
        thing = ExpressionAttributeValues.get(":t")
        return {"Items": [dict(i) for (u, t), i in sorted(self.items.items())
                          if u == usuario and (thing is None or t == thing)]}

    def put_item(self, Item):
        self.llamadas.append("put_item")
        self.items[(Item["userId"], Item["thingName"])] = dict(Item)

    def delete_item(self, Key):
        self.llamadas.append("delete_item")
        self.items.pop((Key["userId"], Key["thingName"]), None)
