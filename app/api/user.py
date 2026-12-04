#  Copyright (c) 2019 Miguel Hernandez University of Elche
#  This file is part of openECOE-API.
#
#      openECOE-API is free software: you can redistribute it and/or modify
#      it under the terms of the GNU General Public License as published by
#      the Free Software Foundation, either version 3 of the License, or
#      (at your option) any later version.
#
#      openECOE-API is distributed in the hope that it will be useful,
#      but WITHOUT ANY WARRANTY; without even the implied warranty of
#      MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#      GNU General Public License for more details.
#
#      You should have received a copy of the GNU General Public License
#      along with openECOE-API.  If not, see <https://www.gnu.org/licenses/>.

from datetime import datetime

from flask import g
from flask_login import current_user
from flask_principal import RoleNeed
from flask_potion import fields, signals
from flask_potion.routes import Relation, Route
from werkzeug.exceptions import Forbidden

from app.api._mainresource import OpenECOEResource
from app.model import db
from app.model.User import Permission, PermissionType, Role, RoleType, User


class ForbiddenSuperadmin(Forbidden):
    description = (
        "You don't have the permission to change superadmin permissions. "
        "It is either read-protected or not readable by the server."
    )


def forbid(exc=Forbidden):
    """Deniega la operación descartando lo que la petición haya dejado pendiente
    en la sesión (el objeto nuevo puede haberse añadido por una relación inversa)."""
    db.session.rollback()
    raise exc


def _has_role(role):
    # Roles de la identidad cargada al inicio de la petición, no los de
    # ``current_user.roles``, que ya puede incluir el rol que se está creando.
    identity = getattr(g, "identity", None)
    return identity is not None and RoleNeed(role) in identity.provides


def is_superadmin():
    return _has_role(RoleType.SUPERADMIN)


def is_org_admin():
    return _has_role(RoleType.ADMIN)


def is_superadmin_user(user):
    """El usuario (no el actual) tiene el rol ``superadmin`` o la marca ``is_superadmin``."""
    return bool(user.is_superadmin) or any(r.name == RoleType.SUPERADMIN for r in user.roles)


def check_can_manage_user(target_user):
    """Solo el superadministrador actúa sobre usuarios de cualquier organización
    o sobre otros superadministradores; el administrador, solo sobre los de la suya."""
    if target_user is None:
        forbid()
    if is_superadmin():
        return
    if is_superadmin_user(target_user):
        forbid()
    if is_org_admin() and target_user.id_organization == current_user.id_organization:
        return
    forbid()


def check_can_change_role(name, user):
    if name == RoleType.SUPERADMIN:
        if not is_superadmin():
            forbid(ForbiddenSuperadmin)
        return
    check_can_manage_user(user)


class RoleResource(OpenECOEResource):
    @Route.GET("/types")
    def roletypes(self) -> fields.String():
        roles = []

        for order, role in enumerate(RoleType, start=0):
            roles.append({"name": role, "order": order})

        return roles

    class Meta:
        name = "roles"
        model = Role
        permissions = {
            "read": ["user:user", "manage"],
            "create": "manage",
            "update": "manage",
            "delete": "manage",
            "manage": ["manage:user", RoleType.SUPERADMIN],
        }

    class Schema:
        user = fields.ToOne("users")
        name = fields.String(enum=RoleType)


class PermissionResource(OpenECOEResource):
    @Route.GET("/types")
    def permissiontypes(self) -> fields.String():
        permissions = []

        for order, permission in enumerate(PermissionType, start=0):
            permissions.append({"name": permission, "order": order})

        return permissions

    class Meta:
        name = "permissions"
        model = Permission
        permissions = {
            "read": ["user:user", "manage"],
            "create": "manage",
            "update": "manage",
            "delete": "manage",
            "manage": ["manage:user", RoleType.SUPERADMIN],
        }

    class Schema:
        user = fields.ToOne("users")
        name = fields.String(enum=PermissionType)


class UserResource(OpenECOEResource):
    # Solo lectura: añadir o quitar por la relación no pasa por las señales de validación.
    roles = Relation(RoleResource, io="r")
    permissions = Relation(PermissionResource, io="r")
    jobs = Relation("jobs", io="r")

    class Meta:
        name = "users"
        model = User
        read_only_fields = ["registered_on", "token_expiration"]
        write_only_fields = ["password", "token"]
        permissions = {
            "read": "manage",
            "create": "manage",
            "update": "manage",
            "delete": "manage",
            "manage": ["manage", "manage:organization", RoleType.SUPERADMIN],
        }

    class Schema:
        organization = fields.ToOne("organizations")

    @Route.GET("/me")
    # trunk-ignore(flake8/F821)
    def me(self) -> fields.Inline("self"):
        if not current_user.is_authenticated:
            return None, 401

        return self.manager.read(current_user.id)


@signals.before_create.connect_via(UserResource)
def on_before_create_user(sender, item):
    if item.is_superadmin and not is_superadmin():
        forbid(ForbiddenSuperadmin)
    item.encode_password(item.password)
    item.registered_on = datetime.now()


@signals.after_update.connect_via(UserResource)
def after_update_user(sender, item, changes):
    if "password" in changes.keys():
        item.encode_password(item.password)


@signals.before_update.connect_via(UserResource)
def before_update_user(sender, item, changes):
    # Un usuario superadministrador solo lo modifica un superadministrador
    if not is_superadmin() and is_superadmin_user(item):
        forbid(ForbiddenSuperadmin)
    # Only superadmin can change superadmin
    if "is_superadmin" in changes.keys():
        if not is_superadmin():
            forbid(ForbiddenSuperadmin)
    # Solo el superadministrador cambia la organización de un usuario
    if "organization" in changes.keys():
        new_org = changes["organization"]
        if getattr(new_org, "id", new_org) != item.id_organization and not is_superadmin():
            forbid()


@signals.before_delete.connect_via(UserResource)
def before_delete_user(sender, item):
    if not is_superadmin() and is_superadmin_user(item):
        forbid(ForbiddenSuperadmin)


@signals.before_create.connect_via(RoleResource)
def before_create_role(sender, item):
    check_can_change_role(item.name, item.user)


@signals.before_update.connect_via(RoleResource)
def before_update_role(sender, item, changes):
    # Se valida el rol actual y el resultante (nuevo nombre y/o nuevo usuario).
    check_can_change_role(item.name, item.user)
    check_can_change_role(changes.get("name", item.name), changes.get("user", item.user))


@signals.before_delete.connect_via(RoleResource)
def before_delete_role(sender, item):
    check_can_change_role(item.name, item.user)


# Modelo de objeto de permiso -> función que devuelve la organización del objeto.
def _org_of_ecoe(ecoe_id):
    from app.model.ECOE import ECOE

    ecoe = db.session.get(ECOE, ecoe_id)
    return ecoe.id_organization if ecoe else None


def _org_of_station(station_id):
    from app.model.Station import Station

    station = db.session.get(Station, station_id)
    return station.ecoe.id_organization if station and station.ecoe else None


def _org_of_user(user_id):
    user = db.session.get(User, user_id)
    return user.id_organization if user else None


_ORG_RESOLVERS = {
    "ecoes": _org_of_ecoe,
    "stations": _org_of_station,
    "organizations": lambda id_object: id_object,
    "users": _org_of_user,
}


def check_can_change_permission(user, object_name, id_object):
    if is_superadmin():
        return
    check_can_manage_user(user)
    resolver = _ORG_RESOLVERS.get(object_name)
    # Objeto desconocido: solo el superadministrador.
    if resolver is None or id_object is None:
        forbid()
    if resolver(id_object) != current_user.id_organization:
        forbid()
    # Tampoco sobre un usuario superadministrador
    if object_name == "users" and is_superadmin_user(db.session.get(User, id_object)):
        forbid()


@signals.before_create.connect_via(PermissionResource)
def before_create_permission_check(sender, item):
    check_can_change_permission(item.user, item.object, item.id_object)


@signals.before_update.connect_via(PermissionResource)
def before_update_permission_check(sender, item, changes):
    check_can_change_permission(item.user, item.object, item.id_object)
    check_can_change_permission(
        changes.get("user", item.user),
        changes.get("object", item.object),
        changes.get("id_object", item.id_object),
    )


@signals.before_delete.connect_via(PermissionResource)
def before_delete_permission_check(sender, item):
    check_can_change_permission(item.user, item.object, item.id_object)
