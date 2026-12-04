#  Copyright (c) 2020 Miguel Hernandez University of Elche
#  This file is part of openECOE-API.
#
#       openECOE-API is free software: you can redistribute it and/or modify
#       it under the terms of the GNU General Public License as published by
#       the Free Software Foundation, either version 3 of the License, or
#       (at your option) any later version.
#
#       openECOE-API is distributed in the hope that it will be useful,
#       but WITHOUT ANY WARRANTY; without even the implied warranty of
#       MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#       GNU General Public License for more details.
#
#       You should have received a copy of the GNU General Public License
#       along with openECOE-API.  If not, see <https://www.gnu.org/licenses/>.

from flask import g
from flask_login import current_user
from flask_potion import ModelResource, fields
from flask_potion.contrib.alchemy import SQLAlchemyManager
from flask_potion.contrib.principals import principals
from flask_principal import RoleNeed
from flask_potion.routes import ItemRoute, Route
from werkzeug.exceptions import Forbidden

from app.api import export
from app.model.User import RoleType

class _MainManager(principals(SQLAlchemyManager)):
    """Las rutas ``Relation`` (POST/DELETE) no pasan por ``create``/``update``/``delete``
    ni por sus señales: se exige permiso de modificación sobre los dos extremos."""

    # Campos ``user``: no se exige ``manage`` sobre el usuario destino, sino que sea de la
    # organización del actor (roles, permisos y ECOE añaden además sus propias validaciones).
    USER_FIELDS = ("user",)

    @staticmethod
    def _actor_is_superadmin():
        """Superadministrador según la identidad de Flask-Principal cargada al inicio de la
        petición. Fuera de una petición con identidad (``g.identity`` ausente) devuelve
        ``False``: el control se aplica entonces sin exención."""
        identity = getattr(g, "identity", None)
        return identity is not None and RoleNeed(RoleType.SUPERADMIN) in identity.provides

    def _check_scope(self, values, current=None):
        """Al fijar o cambiar un campo ToOne, el actor necesita ``manage`` sobre el
        objeto destino (o el permiso que declare ``Meta.relation_scope`` para ese campo;
        ``None`` = sin comprobación adicional). El superadministrador queda exento."""
        if self._actor_is_superadmin():
            return
        scope = self.resource.meta.get("relation_scope") or {}
        for name, field in self.resource.schema.fields.items():
            key = field.attribute or name
            if isinstance(field, fields.ToMany):
                self._check_many(field, key, values, current, scope.get(key, scope.get(name, "manage")))
                continue
            if not isinstance(field, fields.ToOne) or key not in values:
                continue
            target = values[key]
            if target is None:
                continue
            if key in self.USER_FIELDS:
                if current is not None and getattr(current, key, None) == target:
                    continue
                if target.id_organization != current_user.id_organization:
                    raise Forbidden()
                continue
            if current is not None and getattr(current, key, None) == target:
                continue
            needed = scope.get(key, scope.get(name, "manage"))
            if needed is None:
                continue
            if field.target.manager.get_permissions_for_item(target).get(needed) is not True:
                raise Forbidden()

    @staticmethod
    def _check_many(field, key, values, current, needed):
        """ToMany escribibles: ``manage`` sobre cada elemento que se añade o se quita."""
        if key not in values or needed is None:
            return
        new = list(values[key] or [])
        old = list(getattr(current, key, None) or []) if current is not None else []
        changed = [x for x in new if x not in old] + [x for x in old if x not in new]
        for element in changed:
            if field.container.target.manager.get_permissions_for_item(element).get(needed) is not True:
                raise Forbidden()

    def create(self, properties, commit=True):
        self._check_scope(properties)
        return super().create(properties, commit)

    def update(self, item, changes, *args, **kwargs):
        self._check_scope(changes, current=item)
        return super().update(item, changes, *args, **kwargs)

    def relation_add(self, item, attribute, target_resource, target_item):
        self._require_update(item, target_resource, target_item)
        return super().relation_add(item, attribute, target_resource, target_item)

    def relation_remove(self, item, attribute, target_resource, target_item):
        self._require_update(item, target_resource, target_item)
        return super().relation_remove(item, attribute, target_resource, target_item)

    def _require_update(self, item, target_resource, target_item):
        if not self.can_update_item(item) or not target_resource.manager.can_update_item(target_item):
            raise Forbidden()
        # Además, alcance: ``manage`` sobre los dos extremos (el superadministrador, exento).
        if self._actor_is_superadmin():
            return
        if self.get_permissions_for_item(item).get("manage") is not True:
            raise Forbidden()
        if target_resource.manager.get_permissions_for_item(target_item).get("manage") is not True:
            raise Forbidden()


MainManager = _MainManager


class OpenECOEResource(ModelResource):
    @ItemRoute.GET("/permissions")
    def item_permissions(self, item) -> fields.String():
        object_permissions = self.manager.get_permissions_for_item(item)
        return object_permissions

    @Route.GET("/permissions")
    def object_permissions(self) -> fields.String():
        object_permissions = self.manager.get_permissions_for_item(self)
        return object_permissions

    @ItemRoute.GET("/export", rel="exportItem", description="export data to file")
    def item_export(self, item):
        # Only can export if have manage permissions
        object_permissions = self.manager.get_permissions_for_item(item)
        if object_permissions.get("manage") is not True:
            raise Forbidden

        _filename = self.Meta.name

        _dict = {_filename: [item]}

        return export.book_dict(_dict, _filename)

    @Route.GET("/export", rel="export", description="export data to file")
    def object_export(self):
        # Only can export if have manage permissions
        object_permissions = self.manager.get_permissions_for_item(self)
        if object_permissions.get("manage") is not True:
            raise Forbidden

        _query = self.manager.instances().all()

        _filename = self.Meta.name

        _dict = {_filename: _query}

        return export.book_dict(_dict, _filename)

    class Meta:
        manager = MainManager
