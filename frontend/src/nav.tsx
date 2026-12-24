import { type ComponentProps, createContext, useContext } from "react";
import { addressOf, type Place } from "./address";
import type { Home, User } from "./api";

// Bir ekrandan ötekine taşınan soru. Ana ekrana dönerken notThis, az önce sorulan bottur.
export type Carried = { question: string; talking?: boolean; notThis?: number };

type Nav = {
  home: Home;
  user: User;
  place: Place;
  go: (place: Place, carried?: Carried) => void;
  switchUser: (user: number) => void;
  // Ekran değişmeden sol sütunu ve bot listesini tazeler.
  refresh: () => Promise<void>;
};

export const NavContext = createContext<Nav | null>(null);

export function useNav(): Nav {
  const nav = useContext(NavContext);
  if (!nav) throw new Error("NavContext dışında kullanıldı");
  return nav;
}

type LinkProps = Omit<ComponentProps<"a">, "href" | "onClick"> & { to: Place; carried?: Carried };

// Düz tıklamayı sayfa yenilemeden karşılar; yeni sekmede açma tarayıcıya kalır.
export function Link({ to, carried, ...rest }: LinkProps) {
  const { user, go } = useNav();
  return (
    <a
      {...rest}
      href={addressOf(user.id, to)}
      onClick={(event) => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.button !== 0) return;
        event.preventDefault();
        go(to, carried);
      }}
    />
  );
}
