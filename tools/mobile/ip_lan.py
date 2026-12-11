"""Imprime o IP deste computador na rede local (nada se nao achar). Usado pelo Gerar_APK.bat."""
import socket


def obter_ip_lan():
    """Retorna o IPv4 de saída da rede local, sem depender de DNS."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        return ip if not ip.startswith("127.") else ""
    except OSError:
        return ""
    finally:
        s.close()


if __name__ == "__main__":
    print(obter_ip_lan())
