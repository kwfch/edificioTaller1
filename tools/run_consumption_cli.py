from app import create_app


def main():
    app = create_app()
    # Import the stable implementation
    from app.services import consumption_impl

    print('Running consumption tick...')
    consumption_impl.run_consumption_tick(app)
    print('Done')


if __name__ == '__main__':
    main()
