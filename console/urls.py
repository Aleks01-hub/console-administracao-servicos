
from django.urls import path
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView

from . import views, views_redes, views_lb, views_lab
from .decorators import api_login_required, api_write_required


# Sprint 2.5 - auditoria com filtros/paginação (tem prioridade sobre a rota antiga)
from django.contrib.auth.decorators import login_required as _lr25
from . import views_auditoria
urlpatterns = [
    # Sprint 3 - Laboratório virtual (perfil e dono verificados dentro das views)
    path("lab/", login_required(views_lab.pagina_lab), name="pagina_lab"),
    path("api/lab/catalogo/", api_login_required(views_lab.api_catalogo), name="api_lab_catalogo"),
    path("api/lab/capacidade/", api_login_required(views_lab.api_capacidade), name="api_lab_capacidade"),
    path("api/lab/instancias/", api_login_required(views_lab.api_instancias), name="api_lab_instancias"),
    path("api/lab/instancias/<uuid:inst_id>/acao/", api_login_required(views_lab.api_acao), name="api_lab_acao"),
    path("api/lab/tarefas/<uuid:tarefa_id>/", api_login_required(views_lab.api_tarefa), name="api_lab_tarefa"),
    path("api/lab/reconciliar/", api_login_required(views_lab.api_reconciliar), name="api_lab_reconciliar"),
    # Sprint 4 - Balanceamento adaptativo (perfil verificado dentro da view)
    path("lb/", login_required(views_lb.pagina_lb), name="pagina_lb"),
    path("api/lb/", api_login_required(views_lb.api_lb), name="api_lb"),
    path("auditoria/", _lr25(views_auditoria.pagina_auditoria), name="auditoria_filtros"),
    # Sprint 2 - DNS e DHCP (escrita autorizada por perfil dentro da view)
    path("dns/", login_required(views_redes.pagina_dns), name="pagina_dns"),
    path("dhcp/", login_required(views_redes.pagina_dhcp), name="pagina_dhcp"),
    path("api/dns/", api_login_required(views_redes.api_dns), name="api_dns"),
    path("api/dhcp/", api_login_required(views_redes.api_dhcp), name="api_dhcp"),
    path("auditoria/", login_required(views.pagina_auditoria), name="pagina_auditoria"),
    path("api/servico/controlar/", api_write_required(views.api_controlar_servico), name="api_controlar_servico"),
    path("api/servico/configurar/", api_login_required(views.api_configurar_servico), name="api_configurar_servico"),


    path(
    'api/ftp/baixar/',
    api_login_required(views.api_baixar_ftp),
    name='api_baixar_ftp'
),

    # Autenticação
    path(
        'login/',
        LoginView.as_view(
            template_name='console/login.html',
            redirect_authenticated_user=True
        ),
        name='login'
    ),
    path('logout/', LogoutView.as_view(next_page='login'), name='logout'),

    # Páginas protegidas
    path('', login_required(views.index), name='index'),
    path('arquivos/', login_required(views.pagina_arquivos), name='pagina_arquivos'),
    path('email/', login_required(views.pagina_email), name='pagina_email'),
    path('ssh/', login_required(views.pagina_ssh), name='pagina_ssh'),
    path(
    'usuarios/',
    login_required(views.pagina_usuarios),
    name='pagina_usuarios'
),
    # Consultas: qualquer usuário autenticado
    path('api/metricas/', api_login_required(views.api_metricas), name='api_metricas'),
    path('api/ftp/listar/', api_login_required(views.api_listar_arquivos), name='api_listar_arquivos'),
    path('api/email/ler/', api_login_required(views.api_ler_emails), name='api_ler_emails'),
    path('api/ssh/hostname/', api_login_required(views.api_ssh_hostname), name='api_ssh_hostname'),

    # Escrita: ADMIN e OPERADOR
    path('api/ftp/remover/', api_write_required(views.api_remover_ftp), name='api_remover_ftp'),
    path('api/ftp/upload/', api_write_required(views.api_upload_ftp), name='api_upload_ftp'),
    path('api/email/enviar/', api_write_required(views.api_enviar_email), name='api_enviar_email'),
]
