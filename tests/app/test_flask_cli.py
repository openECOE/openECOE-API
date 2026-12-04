#  Copyright (c) 2020 Miguel Hernandez University of Elche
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
import pytest


def test_create_orga(app):
    runner = app.test_cli_runner()
    name = 'Testing Orga'

    # invoke the command directly
    result = runner.invoke(args=['create_orga', '--name', name])
    assert 'Organization {} created'.format(name) in result.output


@pytest.fixture
def org_y_limpieza(app):
    """Crea una organización y, al acabar, borra ella y el usuario que haya creado la CLI."""
    from app.model import db
    from app.model.Organization import Organization
    from app.model.User import Role, User

    email = 'user@openecoe.es'
    org = Organization(name='Org Create User')
    db.session.add(org)
    db.session.commit()

    yield org, email

    db.session.rollback()
    for user in User.query.filter_by(email=email).all():
        Role.query.filter_by(id_user=user.id).delete()
        db.session.delete(user)
    db.session.delete(db.session.get(Organization, org.id))
    db.session.commit()


class TestCreateUser:
    @pytest.mark.parametrize("admin", [True, False])
    @pytest.mark.parametrize("with_org_name", [True, False])
    def test_create_user(self, app, org_y_limpieza, admin, with_org_name):
        from app.model import db
        from app.model.User import Role, RoleType, User

        org, email = org_y_limpieza
        runner = app.test_cli_runner()
        params = ['--email', email, '--password', '1234', '--name', 'User', '--surname', 'Test']

        if with_org_name:
            params += ['--organization_name', org.name]
        else:
            params += ['--organization', str(org.id)]

        params += ['--admin'] if admin else []

        result = runner.invoke(args=['create_user'] + params)
        assert 'User {} created in organization {}'.format(email, org.id) in result.output

        # La CLI confirma en otra sesión: se cierra la transacción de esta (REPEATABLE READ de MySQL)
        # para que vea la fila nueva.
        db.session.rollback()
        user = User.query.filter_by(email=email).first()
        assert user is not None
        assert user.id_organization == org.id
        roles = {r.name for r in Role.query.filter_by(id_user=user.id)}
        if admin:
            assert RoleType.ADMIN in roles
